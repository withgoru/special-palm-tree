import logging
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_feeds_api import ORIGIN, World, code_of

from adapters.config import load_settings
from adapters.db import connect, migrate, write
from api import items
from core.auth import token_hash
from core.saved import shared_address

PAGE = "https://blog.example/post"
# Not a real shortcut.
SHORTCUT = "https://www.icloud.com/shortcuts/0123456789abcdef"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def new_key(client: TestClient) -> str:
    response = client.post("/api/me/save-key")
    assert response.status_code == 201, response.text
    return response.json()["secret"]


def phone(world: World) -> TestClient:
    """As the Shortcut: no cookie and no Origin."""
    client = world.client()
    client.cookies.clear()
    del client.headers["Origin"]
    return client


def share(client: TestClient, key: str, url: str = PAGE, **headers: str):
    return client.post(
        "/api/shortcut",
        json={"url": url},
        headers={"Authorization": f"Bearer {key}", **headers},
    )


def urls(world: World) -> list[object]:
    return [row[0] for row in world.sql("SELECT url FROM items ORDER BY id")]


def test_saves_as_a_link_to_be_sent(world: World) -> None:
    key = new_key(world.client())

    response = share(phone(world), key)

    assert response.status_code == 200, response.text
    assert response.json() == {"status": "ok", "message": "Saved"}
    assert world.sql("SELECT url, owner_id, is_link, pending_notify FROM items") == [
        (PAGE, 1, 1, 1)
    ]


def test_only_the_hash_is_stored(world: World) -> None:
    key = new_key(world.client())

    assert len(key) == 43
    assert world.sql("SELECT key_hash FROM save_keys") == [(token_hash(key),)]


def test_issue_replace_revoke_and_last_use(world: World) -> None:
    client = world.client()
    assert client.get("/api/me/save-key").json() == {
        "key": None,
        "shortcut_url": None,
    }
    first = new_key(client)
    created = world.time
    assert client.get("/api/me/save-key").json()["key"] == {
        "created_at": created,
        "last_used_at": None,
    }

    world.time += 60
    assert share(phone(world), first).status_code == 200
    assert client.get("/api/me/save-key").json()["key"]["last_used_at"] == world.time

    second = new_key(client)
    assert client.get("/api/me/save-key").json()["key"]["last_used_at"] is None
    assert code_of(share(phone(world), first, PAGE + "/2")) == (401, "unauthorized")
    assert share(phone(world), second, PAGE + "/2").status_code == 200

    assert client.delete("/api/me/save-key").status_code == 200
    assert code_of(share(phone(world), second, PAGE + "/3")) == (401, "unauthorized")
    assert urls(world) == [PAGE, PAGE + "/2"]


@pytest.mark.parametrize(
    "authorization", ["", "Bearer", "Bearer x", "Basic {key}", "{key}", "Bearer {key}x"]
)
def test_other_credentials_are_refused(world: World, authorization: str) -> None:
    key = new_key(world.client())

    response = phone(world).post(
        "/api/shortcut",
        json={"url": PAGE},
        headers={"Authorization": authorization.format(key=key)},
    )

    assert code_of(response) == (401, "unauthorized")
    assert urls(world) == []


def test_a_session_cookie_does_not_count(world: World) -> None:
    client = world.client()
    new_key(client)

    response = client.post("/api/shortcut", json={"url": PAGE})

    assert code_of(response) == (401, "unauthorized")
    assert urls(world) == []


def test_the_key_saves_and_does_nothing_else(world: World) -> None:
    key = new_key(world.client())
    client = world.client()
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {key}"}

    assert client.get("/api/items", headers=bearer).status_code == 401
    assert client.get("/api/me", headers=bearer).status_code == 401
    assert client.post("/api/me/save-key", headers=bearer).status_code == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/items"),
        ("POST", "/api/me/save-key"),
        ("DELETE", "/api/me/save-key"),
        ("DELETE", "/api/shortcut"),
        ("PUT", "/api/shortcut"),
        ("POST", "/api/shortcut/"),
        ("POST", "/api/shortcuts"),
    ],
)
def test_every_other_request_still_needs_the_origin(
    world: World, method: str, path: str
) -> None:
    client = world.client()
    key = new_key(client)
    del client.headers["Origin"]

    response = client.request(method, path, headers={"Authorization": f"Bearer {key}"})

    assert code_of(response) == (403, "forbidden_origin")


def test_another_origin_may_use_the_route_but_gets_no_cors(world: World) -> None:
    key = new_key(world.client())

    response = share(phone(world), key, Origin="https://elsewhere.example")

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    preflight = phone(world).options(
        "/api/shortcut",
        headers={"Origin": ORIGIN + ".evil", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_saved_addresses_cannot_be_told_from_new_ones(world: World) -> None:
    key = new_key(world.client())
    client = phone(world)
    new = share(client, key)

    again = share(client, key)

    assert (again.status_code, again.json()) == (new.status_code, new.json())
    assert urls(world) == [PAGE]
    # Both were counted: the limit answers a saved and a new address alike.
    assert world.sql("SELECT count(*) FROM rate_events") == [(2,)]
    for _ in range(28):
        share(client, key)
    for url in (PAGE, PAGE + "/new"):
        assert code_of(share(client, key, url)) == (429, "rate_limited")


def test_the_screen_and_the_key_share_the_hourly_limit(world: World) -> None:
    client = world.client()
    key = new_key(client)
    shortcut = phone(world)
    for number in range(30):
        assert share(shortcut, key, f"{PAGE}/{number}").status_code == 200

    response = client.post("/api/items", json={"url": PAGE})

    assert code_of(response) == (429, "rate_limited")


def test_a_full_list_refuses_saved_and_new_alike(world: World) -> None:
    key = new_key(world.client())
    assert share(phone(world), key).status_code == 200
    world.sql(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 499)"
        " INSERT INTO items (owner_id, dedupe_key) SELECT 1, i FROM n"
    )

    for url in (PAGE, PAGE + "/new"):
        assert code_of(share(phone(world), key, url)) == (409, "save_limit")


def bookmark(world: World, client: TestClient) -> str:
    """A post of a feed that the user bookmarked. Returns its address."""
    url = "https://blog.example/bookmarked"
    world.sql("INSERT INTO feeds (id, url) VALUES (1, 'https://blog.example/rss')")
    world.sql("INSERT INTO subscriptions (user_id, feed_id) VALUES (1, 1)")
    world.sql(
        "INSERT INTO items (id, feed_id, dedupe_key, url, title) "
        "VALUES (1000, 1, 'p', ?, 't')",
        url,
    )
    assert client.post("/api/items/1000/save").status_code == 200
    return url


def links(world: World) -> list[tuple[object, ...]]:
    return world.sql("SELECT id FROM items WHERE is_link = 1")


def test_a_bookmarked_address_becomes_a_link_and_is_counted(world: World) -> None:
    client = world.client()
    key = new_key(client)
    url = bookmark(world, client)

    response = share(phone(world), key, url)

    assert response.json() == {"status": "ok", "message": "Saved"}
    assert len(links(world)) == 1
    assert world.sql("SELECT count(*) FROM rate_events") == [(1,)]


def test_the_hourly_limit_refuses_a_bookmarked_address_too(world: World) -> None:
    client = world.client()
    key = new_key(client)
    url = bookmark(world, client)
    shortcut = phone(world)
    for number in range(30):
        assert share(shortcut, key, f"{PAGE}/{number}").status_code == 200
    before = links(world)

    response = share(shortcut, key, url)

    assert code_of(response) == (429, "rate_limited")
    assert links(world) == before
    # The screen is as before: taking over a bookmark is not counted.
    assert client.post("/api/items", json={"url": url}).status_code == 201


def test_a_full_list_refuses_a_bookmarked_address_too(world: World) -> None:
    client = world.client()
    key = new_key(client)
    url = bookmark(world, client)
    world.sql(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 499)"
        " INSERT INTO items (owner_id, dedupe_key) SELECT 1, i FROM n"
    )

    response = share(phone(world), key, url)

    assert code_of(response) == (409, "save_limit")
    assert links(world) == []
    assert client.post("/api/items", json={"url": url}).status_code == 201


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b'{"url": null}',
        b'{"url": 1}',
        b'["https://blog.example/post"]',
        b"{}",
        b"[" * 20_000,
        b"\xff",
    ],
)
def test_a_malformed_body_has_a_message(world: World, body: bytes) -> None:
    key = new_key(world.client())

    response = phone(world).post(
        "/api/shortcut",
        content=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )

    assert code_of(response) == (400, "invalid_request")
    assert response.json()["message"] == "No address found"
    assert urls(world) == []


def test_an_unexpected_failure_has_a_message(
    world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = new_key(world.client())

    def broken(*_: object) -> int:
        raise RuntimeError(PAGE)

    monkeypatch.setattr(items, "add_url", broken)

    response = share(phone(world), key)

    assert code_of(response) == (500, "failed")
    assert response.json()["message"]
    assert "reason=RuntimeError" in caplog.text
    assert PAGE not in "".join(
        r.getMessage() for r in caplog.records if r.name == "api.shortcut"
    )


def test_a_wrong_key_does_not_take_the_write_lock(world: World) -> None:
    new_key(world.client())
    client = phone(world)
    with closing(connect(world.settings.database_path)) as other, write(other):
        response = share(client, "a" * 43)

    assert code_of(response) == (401, "unauthorized")


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("", "invalid_request"),
        ("x" * 10_001, "invalid_request"),
        ("no address here", "blocked_url"),
        ("http://127.0.0.1/", "blocked_url"),
    ],
)
def test_refused_input_has_a_message(world: World, url: str, code: str) -> None:
    key = new_key(world.client())

    response = share(phone(world), key, url)

    assert code_of(response) == (400, code)
    assert response.json()["message"]
    assert urls(world) == []


def test_messages_are_in_the_account_language(world: World) -> None:
    key = new_key(world.client())
    world.sql("UPDATE users SET locale = 'ko'")

    assert share(phone(world), key).json()["message"] == "담았어요"


@pytest.mark.parametrize(
    ("shared", "address"),
    [
        (PAGE, PAGE),
        (f"  {PAGE}\n", PAGE),
        (f"A title {PAGE}", PAGE),
        (f"[블로그] 제목\n{PAGE}\n", PAGE),
        (f"Read {PAGE}.", PAGE),
        (f"(see {PAGE})", PAGE),
        (f"<{PAGE}>", PAGE),
        (f"{PAGE}\nhttps://other.example/", PAGE),
        ("see https://e.example/a_(b) now", "https://e.example/a_(b)"),
        # A bare address is kept as it is, as on the screen.
        ("https://e.example/a.", "https://e.example/a."),
        ("nothing", "nothing"),
    ],
)
def test_the_address_of_a_shared_text(shared: str, address: str) -> None:
    assert shared_address(shared) == address


def test_the_key_and_the_address_are_not_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    key = new_key(world.client())
    client = phone(world)
    caplog.clear()

    share(client, key)

    # The test client logs its own requests.
    ours = [r for r in caplog.records if not r.name.startswith("httpx")]
    assert all(key not in r.getMessage() for r in ours)
    assert all("blog.example" not in r.getMessage() for r in ours)


def test_log_out_keeps_the_key_and_log_out_everywhere_revokes_it(world: World) -> None:
    client = world.client()
    key = new_key(client)
    assert client.post("/api/auth/logout").status_code == 200
    assert share(phone(world), key).status_code == 200

    assert world.client().post("/api/me/logout-all").status_code == 200

    assert share(phone(world), key, PAGE + "/2").status_code == 401


def test_deleting_the_account_removes_the_key(world: World) -> None:
    client = world.client()
    key = new_key(client)

    response = client.request(
        "DELETE", "/api/me", json={"confirm": "delete my account"}
    )

    assert response.status_code == 200
    assert world.sql("SELECT count(*) FROM save_keys") == [(0,)]
    assert share(phone(world), key).status_code == 401


def test_the_shortcut_link_is_given_when_set(world: World) -> None:
    world.settings = replace(world.settings, shortcut_url=SHORTCUT)

    response = world.client().get("/api/me/save-key")

    assert response.json()["shortcut_url"] == SHORTCUT


@pytest.mark.parametrize(
    ("value", "taken"),
    [
        (SHORTCUT, SHORTCUT),
        (f" {SHORTCUT} ", SHORTCUT),
        (SHORTCUT + "/", SHORTCUT + "/"),
        ("", ""),
        ("https://www.icloud.com/shortcuts/", ""),
        ("http://www.icloud.com/shortcuts/abc", ""),
        ("https://icloud.com/shortcuts/abc", ""),
        ("https://www.icloud.com.evil.example/shortcuts/abc", ""),
        ("https://www.icloud.com/shortcuts/abc?x=1", ""),
        ("javascript:alert(1)", ""),
    ],
)
def test_only_an_icloud_shortcut_link_is_taken(value: str, taken: str) -> None:
    assert load_settings({"SHORTCUT_URL": value}).shortcut_url == taken


def test_the_migration_adds_the_table(tmp_path: Path) -> None:
    with closing(connect(tmp_path / "new.db")) as con:
        migrate(con)
        columns = con.execute("PRAGMA table_info(save_keys)").fetchall()
    assert [column[1] for column in columns] == [
        "user_id",
        "key_hash",
        "created_at",
        "last_used_at",
    ]
