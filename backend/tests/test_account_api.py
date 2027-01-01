"""DELETE /api/me and what it must leave of other users (design.md 3)."""

import asyncio
import json
import sqlite3
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_auth_api import World, ask, check, sign_in

from adapters.auth_store import delete_account
from adapters.collect import collect_due
from adapters.db import connect
from adapters.delivery import deliver_due
from adapters.feed_store import add
from adapters.services import Reply
from adapters.webhook_crypto import encrypt
from core.auth import DELETE_PHRASES, is_delete_phrase
from core.fetch import Page
from core.schedule import INTERVAL

A = "alice@example.com"
B = "bob@example.com"
KEY = bytes(range(32))
HOOK = "https://discord.com/api/webhooks/123456789012345678/token_0123456789abcdef"
MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "messages"
RSS = (
    b'<rss version="2.0"><channel><title>T</title>'
    b"<item><guid>new</guid><title>New</title></item></channel></rss>"
)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def signed_in(world: World, email: str, ip: str) -> TestClient:
    if not world.sql("SELECT 1 FROM invites WHERE email = ?", email):
        world.invite(email)
    client = world.client(ip)
    assert sign_in(world, client, email).status_code == 200
    world.time += 61
    return client


def user_id(world: World, email: str) -> int:
    ((found,),) = world.sql("SELECT id FROM users WHERE email = ?", email)
    assert isinstance(found, int)
    return found


def delete(client: TestClient, confirm: str = "delete my account"):
    return client.request("DELETE", "/api/me", json={"confirm": confirm})


def seed(world: World, a: int, b: int) -> None:
    """Feed 1 is A's alone, 2 shared, 3 B's alone, 4 nobody's (not A's to remove).

    Items 10-12 are posts of feeds 1-3. 20 is A's saved URL, 21 B's; 22 is A's copy
    of a post of the shared feed, 23 B's copy of a post of A's feed.
    """
    with closing(connect(world.settings.database_path)) as con:
        for feed in (1, 2, 3, 4):
            con.execute(
                "INSERT INTO feeds (id, url, status, initialized_at, next_fetch_at) "
                "VALUES (?, ?, 'ok', 1, 0)",
                (feed, f"https://f{feed}.example/rss"),
            )
        for user, feed in ((a, 1), (a, 2), (b, 2), (b, 3)):
            con.execute(
                "INSERT INTO subscriptions (user_id, feed_id) VALUES (?, ?)",
                (user, feed),
            )
        for item, feed in ((10, 1), (11, 2), (12, 3)):
            con.execute(
                "INSERT INTO items (id, feed_id, dedupe_key, title) "
                "VALUES (?, ?, ?, 'post')",
                (item, feed, f"k{item}"),
            )
        for item, owner, source in (
            (20, a, None),
            (21, b, None),
            (22, a, 11),
            (23, b, 10),
        ):
            con.execute(
                "INSERT INTO items "
                "(id, owner_id, dedupe_key, url, title, source_item_id) "
                "VALUES (?, ?, ?, ?, 'saved', ?)",
                (item, owner, f"s{item}", f"https://saved.example/{owner}", source),
            )
        for user, item in ((a, 10), (a, 11), (a, 20), (b, 11), (b, 21), (b, 23)):
            con.execute(
                "INSERT INTO item_states (user_id, item_id, read_at) VALUES (?, ?, 1)",
                (user, item),
            )
        for user, item, status in (
            (a, 10, "sent"),
            (a, 11, "pending"),
            (a, 20, "pending"),
            (b, 11, "pending"),
            (b, 12, "sent"),
            (b, 21, "failed"),
        ):
            con.execute(
                "INSERT INTO deliveries (user_id, item_id, status, next_attempt_at) "
                "VALUES (?, ?, ?, 0)",
                (user, item, status),
            )
        con.executemany(
            "INSERT INTO reminders (item_id, on_date) VALUES (?, '2030-01-01')",
            [(20,), (21,)],
        )
        for user in (a, b):
            con.execute(
                "INSERT INTO save_keys (user_id, key_hash, created_at) "
                "VALUES (?, ?, 1)",
                (user, f"k{user}"),
            )
            con.execute(
                "INSERT INTO rate_events (user_id, kind) VALUES (?, 'url_save')",
                (user,),
            )
            con.execute(
                "UPDATE users SET webhook_enc = ?, webhook_status = 'ok' WHERE id = ?",
                (encrypt(KEY, user, HOOK), user),
            )


def two_users(world: World) -> tuple[TestClient, TestClient, int, int]:
    first = signed_in(world, A, "203.0.113.1")
    second = signed_in(world, B, "203.0.113.2")
    a, b = user_id(world, A), user_id(world, B)
    seed(world, a, b)
    return first, second, a, b


TABLES = (
    "users",
    "invites",
    "sessions",
    "rate_events",
    "save_keys",
    "subscriptions",
    "feeds",
    "items",
    "item_states",
    "deliveries",
    "reminders",
    "login_codes",
    "app_state",
    "deleted_accounts",
)


def snapshot(world: World) -> dict[str, list[dict[str, object]]]:
    with closing(connect(world.settings.database_path)) as con:
        con.row_factory = sqlite3.Row
        return {
            table: sorted(
                (dict(row) for row in con.execute(f"SELECT * FROM {table}")),  # noqa: S608
                key=repr,
            )
            for table in TABLES
        }


def test_deletes_exactly_the_users_data(world: World) -> None:
    client, other, a, b = two_users(world)
    second_device = signed_in(world, A, "203.0.113.3")
    before = snapshot(world)
    # A table added later has to be considered here.
    assert {
        name
        for (name,) in world.sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'"
        )
    } == {*TABLES, "schema_migrations"}

    response = delete(client)

    assert (response.status_code, response.json()) == (200, {"status": "ok"})
    assert response.headers["set-cookie"].startswith('__Host-session=""')
    gone: dict[str, Callable[[dict[str, object]], bool]] = {
        "users": lambda row: row["id"] == a,
        "invites": lambda row: row["email"] == A,
        "sessions": lambda row: row["user_id"] == a,
        "rate_events": lambda row: row["user_id"] == a,
        "save_keys": lambda row: row["user_id"] == a,
        "subscriptions": lambda row: row["user_id"] == a,
        "feeds": lambda row: row["id"] == 1,
        "items": lambda row: row["id"] in (10, 20, 22),
        "item_states": lambda row: row["user_id"] == a,
        "deliveries": lambda row: row["user_id"] == a,
        "reminders": lambda row: row["item_id"] == 20,
    }
    expected = {
        table: [row for row in rows if (table not in gone or not gone[table](row))]
        for table, rows in before.items()
    }
    # B's copy of a post of A's feed stays, without its source.
    for row in expected["items"]:
        if row["id"] == 23:
            row["source_item_id"] = None
    expected["items"].sort(key=repr)
    expected["deleted_accounts"] = [{"user_id": a, "deleted_at": world.time}]
    assert snapshot(world) == expected
    for table, filtered in gone.items():
        assert any(filtered(row) for row in before[table]), table

    assert client.get("/api/me").status_code == 401
    assert second_device.get("/api/me").status_code == 401
    assert other.get("/api/me").json()["email"] == B
    assert user_id(world, B) == b


def test_address_is_not_left_in_the_file(world: World) -> None:
    client, _, _, _ = two_users(world)
    assert delete(client).status_code == 200
    world.sql("PRAGMA wal_checkpoint(TRUNCATE)")
    assert A.encode() not in world.settings.database_path.read_bytes()


@pytest.mark.parametrize("confirm", ["", "delete", "delete my accounts", A, "삭제"])
def test_wrong_phrase_deletes_nothing(world: World, confirm: str) -> None:
    client, _, _, _ = two_users(world)
    before = snapshot(world)
    response = delete(client, confirm)
    assert (response.status_code, response.json()) == (
        400,
        {"error": "confirmation_mismatch"},
    )
    assert snapshot(world) == before


def test_needs_phrase_session_and_origin(world: World) -> None:
    client, _, _, _ = two_users(world)
    before = snapshot(world)
    assert client.delete("/api/me").status_code == 400
    assert client.request("DELETE", "/api/me", json={}).status_code == 400
    for origin in ("https://evil.example", ""):
        response = client.request(
            "DELETE",
            "/api/me",
            json={"confirm": "delete my account"},
            headers={"Origin": origin},
        )
        assert response.status_code == 403
    assert delete(world.client("203.0.113.9")).status_code == 401
    assert snapshot(world) == before


def test_phrases_match_the_screen() -> None:
    for locale, phrase in DELETE_PHRASES.items():
        messages = json.loads((MESSAGES / f"{locale}.json").read_text("utf-8"))
        assert messages["delete_phrase"] == phrase
    assert is_delete_phrase("  Delete My Account ")
    # As typed on a system that decomposes Hangul.
    assert is_delete_phrase(unicodedata.normalize("NFD", DELETE_PHRASES["ko"]))


def test_signing_up_again_needs_a_new_invite_and_gets_a_new_id(world: World) -> None:
    client, _, a, _ = two_users(world)
    # A code asked for before the deletion does not bring the account back.
    other_tab = world.client("203.0.113.4")
    ask(other_tab, A)
    code = world.mails[-1]["code"]
    assert delete(client, "계정 삭제").status_code == 200
    assert check(other_tab, code, A).status_code == 400
    assert world.sql("SELECT count(*) FROM users") == [(1,)]
    assert world.sql("SELECT count(*) FROM login_codes WHERE used_at IS NULL")

    world.time += 61
    signed_in(world, A, "203.0.113.5")
    assert user_id(world, A) > a


def test_failure_rolls_everything_back(world: World) -> None:
    _, _, a, _ = two_users(world)
    world.sql(
        "CREATE TRIGGER boom BEFORE DELETE ON feeds BEGIN SELECT RAISE(ABORT, 'x'); END"
    )
    before = snapshot(world)
    with closing(connect(world.settings.database_path)) as con:
        with pytest.raises(sqlite3.IntegrityError):
            delete_account(con, a, world.time)
    assert snapshot(world) == before


def test_deleting_twice_is_harmless(world: World) -> None:
    _, _, a, _ = two_users(world)
    with closing(connect(world.settings.database_path)) as con:
        delete_account(con, a, world.time)
        after = snapshot(world)
        delete_account(con, a, world.time + 5)
    assert snapshot(world) == after


def test_a_feed_added_in_flight_leaves_nothing(world: World) -> None:
    """The write after a fetch, for an account deleted while it ran."""
    _, _, a, _ = two_users(world)
    with closing(connect(world.settings.database_path)) as con:
        delete_account(con, a, world.time)
        before = snapshot(world)
        with pytest.raises(sqlite3.IntegrityError):
            add(con, a, "https://late.example/rss", "Late", world.time)
    assert snapshot(world) == before


@pytest.mark.parametrize("status", [200, 404, 429, 500])
def test_deletion_during_a_send(world: World, status: int) -> None:
    _, _, a, b = two_users(world)
    # Only A has something to send.
    world.sql("DELETE FROM deliveries WHERE user_id = ?", b)
    after: list[dict[str, list[dict[str, object]]]] = []

    async def send(url: str, body: bytes) -> Reply:
        with closing(connect(world.settings.database_path)) as con:
            delete_account(con, a, world.time)
        after.append(snapshot(world))
        return Reply(status, b"{}")

    asyncio.run(
        deliver_due(world.settings.database_path, KEY, send, lambda: world.time)
    )

    assert len(after) == 1
    assert snapshot(world) == after[0]


def test_deletion_during_a_fetch(world: World) -> None:
    _, _, a, _ = two_users(world)
    world.time += INTERVAL
    world.sql("UPDATE feeds SET next_fetch_at = ? WHERE id != 1", world.time + 1)

    async def fetch(url: str, **_: object) -> Page:
        with closing(connect(world.settings.database_path)) as con:
            delete_account(con, a, world.time)
        return Page(url, RSS)

    asyncio.run(collect_due(world.settings.database_path, fetch, lambda: world.time))

    assert world.sql("SELECT id FROM feeds ORDER BY id") == [(2,), (3,), (4,)]
    assert world.sql("SELECT count(*) FROM items WHERE feed_id = 1") == [(0,)]
    assert world.sql("PRAGMA foreign_key_check") == []
