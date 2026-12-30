import asyncio
import json
import logging
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_auth_api import ORIGIN, World, sign_in

from adapters.config import load_settings
from adapters.db import connect, write
from adapters.services import ServiceError, send_webhook_check
from adapters.webhook_crypto import decrypt, encrypt
from api.app import create_app
from core.webhook import is_webhook_url

KEY = bytes(range(32))
TOKEN = "Secret-token_0123456789abcdefWXYZ"
URL = f"https://discord.com/api/webhooks/123456789012345678/{TOKEN}"


class Hooks(World):
    """World, plus a fake Discord."""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.settings = replace(self.settings, webhook_key=KEY)
        self.sent: list[tuple[str, dict[str, object]]] = []
        self.answer = 204
        self.broken: Exception | None = None
        self.during = lambda: None

    async def post(
        self, url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, bytes]:
        if not url.startswith("https://discord.com/"):
            return await super().post(url, headers, body)
        self.sent.append((url, json.loads(body)))
        self.during()
        if self.broken:
            raise self.broken
        return self.answer, b""

    def signed_in(self, **changes: str | bytes) -> TestClient:
        self.invite()
        app = create_app(
            replace(self.settings, **changes),  # pyright: ignore[reportArgumentType]
            self.post,
            lambda: self.time,
        )
        client = TestClient(
            app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=("1.2.3.4", 1)
        )
        assert sign_in(self, client).status_code == 200
        return client

    def row(self) -> tuple[object, ...]:
        return self.sql("SELECT webhook_enc, webhook_status FROM users")[0]

    def dump(self) -> str:
        con = connect(self.settings.database_path)
        try:
            return "\n".join(con.iterdump())
        finally:
            con.close()


@pytest.fixture
def hooks(tmp_path: Path) -> Iterator[Hooks]:
    yield Hooks(tmp_path / "app.db")


def put(client: TestClient, url: str = URL):
    return client.put("/api/me/webhook", json={"url": url})


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        URL.replace("https", "http"),
        URL.replace("discord.com", "discordapp.com"),
        URL.replace("discord.com", "ptb.discord.com"),
        URL.replace("discord.com", "discord.com.evil.example"),
        URL.replace("discord.com", "evil.example"),
        URL.replace("discord.com", "discord.com:443"),
        URL.replace("discord.com", "user@discord.com"),
        URL.replace("discord.com", "discord.com@evil.example"),
        URL.replace("discord.com", "DISCORD.com"),
        URL.replace("discord.com", "discord.com."),
        URL.replace("123456789012345678", "abc"),
        URL.replace("123456789012345678", "\uff11\uff12"),
        URL.replace("/api/", "/api/v10/"),
        URL.replace("/api/", "//api/"),
        URL + "/",
        URL + "/slack",
        URL + "?wait=true",
        URL + "?",
        URL + "#x",
        URL + "\\..",
        URL + "%2F..",
        URL + "\n" + URL,
        "https://discord.com/api/webhooks/1/short",
        URL + "a" * 600,
    ],
)
def test_rejects_other_addresses(hooks: Hooks, url: str) -> None:
    client = hooks.signed_in()
    response = put(client, url)
    assert response.status_code == 400
    assert response.json()["error"] in ("invalid_webhook_url", "invalid_request")
    assert TOKEN not in response.text
    assert hooks.sent == []
    assert hooks.row() == (None, "none")
    assert hooks.sql("SELECT count(*) FROM rate_events") == [(0,)]


def test_save_show_replace_and_remove(
    hooks: Hooks, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client = hooks.signed_in()

    response = put(client, f"  {URL}\n")
    assert response.json() == {"webhook_status": "ok", "webhook_last4": "WXYZ"}
    ((url, message),) = hooks.sent
    assert url == URL
    assert message["allowed_mentions"] == {"parse": []}
    assert "connected" in str(message["content"])
    value, status = hooks.row()
    assert status == "ok"
    assert decrypt(KEY, 1, str(value)) == URL
    me = client.get("/api/me")
    assert me.json()["webhook_last4"] == "WXYZ"
    for text in (response.text, me.text, hooks.dump(), caplog.text):
        assert TOKEN not in text

    # The same address again is stored with a new nonce.
    assert put(client).status_code == 200
    assert hooks.row()[0] != value

    hooks.sql("INSERT INTO items (owner_id, dedupe_key) VALUES (1, 'a')")
    hooks.sql("INSERT INTO items (owner_id, dedupe_key) VALUES (1, 'b')")
    hooks.sql("INSERT INTO deliveries (user_id, item_id) VALUES (1, 1)")
    hooks.sql("INSERT INTO deliveries (user_id, item_id, status) VALUES (1, 2, 'sent')")
    assert client.delete("/api/me/webhook").status_code == 200
    assert hooks.row() == (None, "none")
    assert hooks.sql("SELECT item_id FROM deliveries") == [(2,)]
    assert client.get("/api/me").json()["webhook_last4"] is None


@pytest.mark.parametrize(
    ("answer", "broken", "status", "code"),
    [
        (401, None, 422, "webhook_rejected"),
        (404, None, 422, "webhook_rejected"),
        (302, None, 422, "webhook_rejected"),
        (429, None, 502, "discord_unavailable"),
        (500, None, 502, "discord_unavailable"),
        (204, ServiceError("timeout"), 502, "discord_unavailable"),
        (204, RuntimeError(URL), 502, "discord_unavailable"),
    ],
)
def test_failed_test_send_saves_nothing(
    hooks: Hooks,
    caplog: pytest.LogCaptureFixture,
    answer: int,
    broken: Exception | None,
    status: int,
    code: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    client = hooks.signed_in()
    assert put(client).status_code == 200
    before = hooks.row()
    hooks.answer, hooks.broken = answer, broken

    response = put(client, URL.replace("123", "999"))

    assert (response.status_code, response.json()) == (status, {"error": code})
    assert hooks.row() == before
    assert TOKEN not in caplog.text


def test_five_test_sends_an_hour(hooks: Hooks) -> None:
    client = hooks.signed_in()
    hooks.answer = 404
    for _ in range(5):
        assert put(client).status_code == 422
    hooks.answer = 204
    response = put(client)
    assert (response.status_code, response.json()) == (429, {"error": "rate_limited"})
    assert len(hooks.sent) == 5
    hooks.time += 3600
    assert put(client).status_code == 200


def test_limit_holds_for_simultaneous_requests(hooks: Hooks) -> None:
    client = hooks.signed_in()
    start = threading.Barrier(12)

    def attempt(_: int) -> int:
        start.wait()
        return put(client).status_code

    with ThreadPoolExecutor(12) as pool:
        statuses = list(pool.map(attempt, range(12)))

    assert len(hooks.sent) == 5
    assert statuses.count(429) == 7
    # Some of the five may find that another one saved first.
    assert set(statuses) <= {200, 409, 429}
    assert 200 in statuses


def test_no_transaction_during_the_send_and_late_save_is_refused(
    hooks: Hooks,
) -> None:
    client = hooks.signed_in()
    assert put(client).status_code == 200

    def disconnect() -> None:
        con = connect(hooks.settings.database_path)
        try:
            con.execute("PRAGMA busy_timeout = 0")
            with write(con):
                con.execute(
                    "UPDATE users SET webhook_enc = NULL, webhook_status = 'none'"
                )
        finally:
            con.close()

    hooks.during = disconnect
    response = put(client)
    assert (response.status_code, response.json()) == (
        409,
        {"error": "webhook_changed"},
    )
    assert hooks.row() == (None, "none")


def test_without_the_key_nothing_is_saved_or_shown(hooks: Hooks) -> None:
    client = hooks.signed_in(webhook_key=b"")
    value = encrypt(KEY, 1, URL)
    hooks.sql("UPDATE users SET webhook_enc = ?, webhook_status = 'ok'", value)

    response = put(client)
    assert (response.status_code, response.json()) == (503, {"error": "unavailable"})
    assert hooks.sent == []
    me = client.get("/api/me").json()
    assert (me["webhook_status"], me["webhook_last4"]) == ("unreadable", None)
    assert hooks.row() == (value, "ok")
    assert client.delete("/api/me/webhook").status_code == 200


def test_needs_session_and_own_origin(hooks: Hooks) -> None:
    client = hooks.client()
    assert put(client).status_code == 401
    assert client.delete("/api/me/webhook").status_code == 401
    assert client.put("/api/me/locale", json={"locale": "ko"}).status_code == 401
    other = client.put(
        "/api/me/webhook", json={"url": URL}, headers={"Origin": "https://evil.test"}
    )
    assert other.status_code == 403
    assert hooks.sent == []


def test_locale_is_saved_and_used_for_the_test_message(hooks: Hooks) -> None:
    client = hooks.signed_in()
    response = client.put("/api/me/locale", json={"locale": "ko"})
    assert response.json() == {"locale": "ko"}
    assert client.get("/api/me").json()["locale"] == "ko"
    assert put(client).status_code == 200
    assert "연결" in str(hooks.sent[0][1]["content"])
    other = client.put("/api/me/locale", json={"locale": "fr"})
    assert other.json() == {"locale": "en"}


def test_encrypted_value_is_bound_to_the_user_and_key() -> None:
    value = encrypt(KEY, 1, URL)
    assert TOKEN not in value
    assert decrypt(KEY, 1, value) == URL
    assert decrypt(KEY, 2, value) is None
    assert decrypt(bytes(32), 1, value) is None
    assert decrypt(b"", 1, value) is None
    for damaged in ("", "%%%", value[:-4], "A" * len(value)):
        assert decrypt(KEY, 1, damaged) is None


@pytest.mark.parametrize("key", ["", "a" * 63, "a" * 66, "z" * 64])
def test_unusable_key_counts_as_unset(key: str) -> None:
    assert load_settings({"WEBHOOK_KEY": key}).webhook_key == b""


def test_key_is_read_and_hidden() -> None:
    settings = load_settings({"WEBHOOK_KEY": KEY.hex()})
    assert settings.webhook_key == KEY
    assert "webhook_key" not in repr(settings)


async def _unused(url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
    raise AssertionError("no request may be made")


def test_send_refuses_other_addresses() -> None:
    assert is_webhook_url(URL)
    with pytest.raises(ServiceError, match="blocked_url"):
        asyncio.run(send_webhook_check(_unused, "https://evil.example/", "en"))
