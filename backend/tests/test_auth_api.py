import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient

from adapters.config import Settings
from adapters.db import connect, migrate
from adapters.services import RESEND_URL, SITEVERIFY_URL, ServiceError
from api.app import create_app

ORIGIN = "https://app.example"
EMAIL = "friend@example.com"


class World:
    """A migrated database, a clock and fake Turnstile and Resend."""

    def __init__(self, path: Path) -> None:
        self.time = 1_000_000
        self.mails: list[dict[str, str]] = []
        self.siteverify: list[dict[str, list[str]]] = []
        self.mail_status = 200
        self.turnstile_down = False
        self.settings = Settings(
            database_path=path,
            service_domain="app.example",
            mail_from="login@app.example",
            auth_secret="a" * 32,
            resend_api_key="resend-key",
            turnstile_secret="turnstile-key",
        )
        with closing(connect(path)) as con:
            migrate(con)

    async def post(
        self, url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        if url == SITEVERIFY_URL:
            if self.turnstile_down:
                raise ServiceError("network")
            form = parse_qs(body.decode())
            self.siteverify.append(form)
            success = form["response"] == ["human"]
            return 200, json.dumps({"success": success}).encode()
        assert url == RESEND_URL
        assert headers["Authorization"] == "Bearer resend-key"
        message = json.loads(body)
        code = re.findall(r"[0-9]{6}", message["subject"])[0]
        self.mails.append(
            {"to": message["to"][0], "code": code, "subject": message["subject"]}
        )
        return self.mail_status, b"{}"

    def client(self, ip: str = "203.0.113.1", **changes: str) -> TestClient:
        app = create_app(
            replace(self.settings, **changes), self.post, lambda: self.time
        )
        return TestClient(
            app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=(ip, 1234)
        )

    def sql(self, query: str, *values: object) -> list[tuple[object, ...]]:
        with closing(connect(self.settings.database_path)) as con:
            return con.execute(query, values).fetchall()

    def invite(self, email: str = EMAIL) -> None:
        self.sql("INSERT INTO invites (email) VALUES (?)", email)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def ask(client: TestClient, email: str = EMAIL, **extra: str):
    body = {"email": email, "turnstile_token": "human", **extra}
    return client.post("/api/auth/request", json=body)


def check(client: TestClient, code: str, email: str = EMAIL, **extra: str):
    body = {"email": email, "code": code, **extra}
    return client.post("/api/auth/verify", json=body)


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def sign_in(world: World, client: TestClient, email: str = EMAIL):
    ask(client, email)
    return check(client, world.mails[-1]["code"], email)


def test_signup_login_and_logout(world: World) -> None:
    world.invite()
    client = world.client()

    response = ask(client, "  Friend@Example.COM ", locale="ko")
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-challenge=")
    for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=600"):
        assert attribute in cookie
    assert "Domain" not in cookie
    assert world.mails[0]["to"] == EMAIL
    assert world.mails[0]["subject"].startswith("로그인 코드")
    assert world.siteverify[0]["remoteip"] == ["203.0.113.1"]

    response = check(client, world.mails[0]["code"], locale="ko")
    assert response.status_code == 200
    session = response.headers.get_list("set-cookie")[0]
    assert session.startswith("__Host-session=")
    for attribute in (
        "HttpOnly",
        "Secure",
        "SameSite=lax",
        "Path=/",
        "Max-Age=2592000",
    ):
        assert attribute in session
    token = client.cookies["__Host-session"]
    assert world.sql("SELECT token_hash FROM sessions") != [(token,)]
    me = client.get("/api/me").json()
    assert re.fullmatch(r"[0-9a-f]{64}", me.pop("account"))
    assert me == {
        "email": EMAIL,
        "locale": "ko",
        "webhook_status": "none",
        "webhook_last4": None,
        "remind_time": "08:30",
        "time_zone": None,
    }

    assert client.post("/api/auth/logout").status_code == 200
    assert world.sql("SELECT count(*) FROM sessions") == [(0,)]
    client.cookies.set("__Host-session", token)
    assert client.get("/api/me").status_code == 401


def test_logout_all_and_expiry(world: World) -> None:
    world.invite()
    first, second = world.client(), world.client("203.0.113.2")
    assert sign_in(world, first).status_code == 200
    world.time += 61
    assert sign_in(world, second).status_code == 200

    assert first.post("/api/me/logout-all").status_code == 200
    assert second.get("/api/me").status_code == 401

    world.time += 61
    third = world.client("203.0.113.3")
    sign_in(world, third)
    world.time += 30 * 24 * 3600 - 1
    assert third.get("/api/me").status_code == 200
    world.time += 1
    assert third.get("/api/me").status_code == 401


def test_uninvited_address_gets_the_same_answer_and_no_mail(world: World) -> None:
    world.invite()
    invited = ask(world.client())
    other = ask(world.client("203.0.113.2"), "stranger@example.com")

    assert (invited.status_code, invited.json()) == (other.status_code, other.json())
    assert "__Host-challenge=" in other.headers["set-cookie"]
    assert [mail["to"] for mail in world.mails] == [EMAIL]


def test_existing_account_needs_no_invite(world: World) -> None:
    world.sql("INSERT INTO users (email, locale) VALUES (?, 'ko')", EMAIL)
    client = world.client()
    assert sign_in(world, client).status_code == 200
    # No locale sent: the stored one stays.
    assert client.get("/api/me").json()["locale"] == "ko"


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ({"shown_locale": "ko"}, "ko"),
        ({"locale": "en", "shown_locale": "ko"}, "en"),
        ({}, "en"),
    ],
)
def test_new_account_language(world: World, sent: dict[str, str], stored: str) -> None:
    world.invite()
    client = world.client()
    ask(client)
    assert check(client, world.mails[0]["code"], **sent).status_code == 200
    assert client.get("/api/me").json()["locale"] == stored


def test_shown_language_keeps_an_existing_account(world: World) -> None:
    world.sql("INSERT INTO users (email, locale) VALUES (?, 'ko')", EMAIL)
    client = world.client()
    ask(client)
    assert check(client, world.mails[0]["code"], shown_locale="en").status_code == 200
    assert client.get("/api/me").json()["locale"] == "ko"


def test_code_is_bound_to_address_and_browser(world: World) -> None:
    world.invite()
    world.invite("b@example.com")
    client = world.client()
    ask(client)
    code = world.mails[0]["code"]

    stolen = world.client("203.0.113.2")
    assert check(stolen, code).status_code == 400
    ask(stolen, "b@example.com")
    assert check(stolen, code).status_code == 400
    # A's code with B's address, in A's browser.
    response = check(client, code, "b@example.com")
    assert (response.status_code, response.json()) == (400, {"error": "invalid_code"})
    assert world.sql("SELECT count(*) FROM users") == [(0,)]

    assert check(client, code).status_code == 200


def test_code_works_once(world: World) -> None:
    world.invite()
    client = world.client()
    ask(client)
    challenge = client.cookies["__Host-challenge"]
    assert check(client, world.mails[0]["code"]).status_code == 200
    client.cookies.set("__Host-challenge", challenge)
    assert check(client, world.mails[0]["code"]).status_code == 400


@pytest.mark.parametrize(("failures", "status"), [(4, 200), (5, 400)])
def test_attempts(world: World, failures: int, status: int) -> None:
    world.invite()
    client = world.client()
    ask(client)
    code = world.mails[0]["code"]
    for _ in range(failures):
        assert check(client, wrong(code)).status_code == 400
    assert check(client, code).status_code == status


@pytest.mark.parametrize(("age", "status"), [(599, 200), (600, 400)])
def test_expiry(world: World, age: int, status: int) -> None:
    world.invite()
    client = world.client()
    ask(client)
    world.time += age
    assert check(client, world.mails[0]["code"]).status_code == status


def test_new_code_replaces_the_old_one_of_the_same_browser(world: World) -> None:
    world.invite()
    client, other = world.client(), world.client("203.0.113.2")
    ask(client)
    challenge = client.cookies["__Host-challenge"]
    world.time += 61
    ask(other)
    world.time += 61
    ask(client)
    assert client.cookies["__Host-challenge"] == challenge
    old, others, new = (mail["code"] for mail in world.mails)

    assert check(other, others).status_code == 200
    if old != new:
        assert check(client, old).status_code == 400
    assert check(client, new).status_code == 200


def test_resend_within_a_minute_keeps_the_code(world: World) -> None:
    world.invite()
    client = world.client()
    ask(client)
    world.time += 59
    assert ask(client).status_code == 200
    assert len(world.mails) == 1
    assert check(client, world.mails[0]["code"]).status_code == 200


def test_per_address_limit(world: World) -> None:
    world.invite()
    for n in range(7):
        assert ask(world.client(f"203.0.113.{n}")).status_code == 200
        world.time += 60
    assert len(world.mails) == 5
    world.time += 24 * 3600
    ask(world.client())
    assert len(world.mails) == 6


def test_per_ip_limit(world: World) -> None:
    for n in range(5):
        world.invite(f"u{n}@example.com")
    for n in range(4):
        response = ask(world.client("2001:db8::" + str(n)), f"u{n}@example.com")
        assert response.status_code == 200
    assert len(world.mails) == 3
    world.time += 3600
    ask(world.client("2001:db8::9"), "u4@example.com")
    assert len(world.mails) == 4


def test_requests_without_mail_count_for_the_ip_only(world: World) -> None:
    world.invite()
    for _ in range(3):
        ask(world.client(), "stranger@example.com")
    ask(world.client())
    assert world.mails == []
    ask(world.client("203.0.113.2"))
    assert len(world.mails) == 1


def test_daily_limit_keeps_a_share_for_users(world: World) -> None:
    for n in range(32):
        world.invite(f"new{n}@example.com")
    for n in range(21):
        world.sql("INSERT INTO users (email) VALUES (?)", f"old{n}@example.com")
    # One IP each, so that only the total applies.
    ips = (f"198.51.100.{n}" for n in range(200))
    for n in range(31):
        ask(world.client(next(ips)), f"new{n}@example.com")
    assert len(world.mails) == 30
    for n in range(21):
        assert ask(world.client(next(ips)), f"old{n}@example.com").status_code == 200
    assert len(world.mails) == 50


def test_at_most_ten_accounts(world: World) -> None:
    for n in range(9):
        world.sql("INSERT INTO users (email) VALUES (?)", f"old{n}@example.com")
    world.invite()
    world.invite("late@example.com")

    assert sign_in(world, world.client()).status_code == 200
    response = sign_in(world, world.client("203.0.113.2"), "late@example.com")
    assert (response.status_code, response.json()) == (403, {"error": "signup_closed"})
    assert world.sql("SELECT count(*) FROM users") == [(10,)]
    assert world.sql("SELECT count(*) FROM sessions") == [(1,)]
    # Existing users still get in.
    world.time += 61
    assert sign_in(world, world.client("203.0.113.3")).status_code == 200


def test_invite_removed_before_verify(world: World) -> None:
    world.invite()
    client = world.client()
    ask(client)
    world.sql("DELETE FROM invites")
    response = check(client, world.mails[0]["code"])
    assert (response.status_code, response.json()) == (400, {"error": "invalid_code"})
    assert world.sql("SELECT count(*) FROM users") == [(0,)]


@pytest.mark.parametrize(("mode", "mails"), [("open", 1), ("", 0), ("typo", 0)])
def test_signup_mode(world: World, mode: str, mails: int) -> None:
    client = world.client(signup_mode=mode)
    ask(client)
    assert len(world.mails) == mails
    if mails:
        assert check(client, world.mails[0]["code"]).status_code == 200


def test_turnstile(world: World) -> None:
    world.invite()
    client = world.client()
    response = ask(client, turnstile_token="robot")
    assert (response.status_code, response.json()) == (
        400,
        {"error": "turnstile_failed"},
    )
    assert "set-cookie" not in response.headers
    world.turnstile_down = True
    assert ask(client).status_code == 503
    assert world.sql("SELECT count(*) FROM login_codes") == [(0,)]
    assert world.mails == []


@pytest.mark.parametrize(
    "missing", ["auth_secret", "turnstile_secret", "resend_api_key", "mail_from"]
)
def test_fails_closed_without_settings(world: World, missing: str) -> None:
    world.invite()
    client = world.client(**{missing: ""})
    assert ask(client).status_code == 503
    assert world.siteverify == []
    assert client.get("/api/ping").status_code == 200
    if missing == "auth_secret":
        assert check(client, "000000").status_code == 503


def test_state_changes_need_our_origin(world: World) -> None:
    world.invite()
    client = world.client()
    sign_in(world, client)
    for origin in ("https://evil.example", ""):
        for path in ("/api/auth/logout", "/api/me/logout-all", "/api/auth/request"):
            response = client.post(path, headers={"Origin": origin})
            assert response.status_code == 403
    assert client.get("/api/me").status_code == 200


def test_invalid_body_is_not_echoed(world: World) -> None:
    response = world.client().post("/api/auth/request", json={"email": EMAIL})
    assert (response.status_code, response.json()) == (
        400,
        {"error": "invalid_request"},
    )


def test_logs_hold_no_address_or_code(
    world: World,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    world.invite()
    world.mail_status = 500
    assert ask(world.client()).status_code == 200

    def broken(*_: object, **__: object) -> bool:
        raise sqlite3.OperationalError(EMAIL)

    monkeypatch.setattr("api.auth.record_request", broken)
    assert ask(world.client("203.0.113.2")).status_code == 200

    output = caplog.text + "".join(capsys.readouterr())
    assert "reason=http_500" in output
    assert "reason=OperationalError" in output
    assert EMAIL not in output
    assert world.mails[0]["code"] not in output


def test_console_mail_for_local_runs(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.invite()
    app = create_app(
        replace(
            world.settings,
            service_domain="",
            resend_api_key="",
            mail_from="",
            mail_console=True,
        ),
        world.post,
    )
    local = "http://localhost:5173"
    client = TestClient(app, base_url="https://localhost", headers={"Origin": local})
    assert ask(client).status_code == 200
    code = re.findall(r"local login code: ([0-9]{6})", capsys.readouterr().out)[0]
    assert check(client, code).status_code == 200
    assert world.mails == []


@pytest.mark.parametrize("invited", [True, False])
def test_own_code_is_discarded_whether_or_not_the_next_address_is_invited(
    world: World, invited: bool
) -> None:
    world.invite()
    if invited:
        world.invite("b@example.com")
    client = world.client()
    ask(client)
    code = world.mails[0]["code"]
    ask(client, "b@example.com")

    assert check(client, code).status_code == 400


@pytest.mark.parametrize("email", [EMAIL, "stranger@example.com"])
def test_attempts_are_written_with_or_without_a_mailed_code(
    world: World, email: str
) -> None:
    world.invite()
    client = world.client()
    ask(client, email)
    check(client, "000000", email)

    assert world.sql("SELECT attempts FROM login_codes") == [(1,)]


def test_account_value_for_the_device(world: World) -> None:
    world.invite()
    world.invite("other@example.com")
    first, second = world.client(), world.client("203.0.113.2")
    sign_in(world, first)
    sign_in(world, second, "other@example.com")

    def account(client: TestClient) -> str:
        return client.get("/api/me").json()["account"]

    mine = account(first)
    assert account(first) == mine
    assert account(second) != mine
    # The same id with another time of creation, as after a restore.
    world.sql("UPDATE users SET created_at = created_at + 1 WHERE email = ?", EMAIL)
    assert account(first) != mine


def test_account_value_follows_the_secret(world: World) -> None:
    world.invite()
    client = world.client()
    sign_in(world, client)
    token = client.cookies["__Host-session"]
    mine = client.get("/api/me").json()["account"]

    for secret, expected in (("b" * 32, str), ("", type(None))):
        other = world.client(auth_secret=secret)
        other.cookies.set("__Host-session", token)
        value = other.get("/api/me").json()["account"]
        assert isinstance(value, expected) and value != mine
