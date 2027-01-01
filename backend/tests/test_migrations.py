"""Applies every migration to an empty SQLite database and checks the schema."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from adapters.db import connect, migrate

MIGRATIONS = sorted((Path(__file__).parent.parent / "migrations").glob("*.sql"))


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    con = connect(tmp_path / "app.db")
    migrate(con)
    con.executescript(
        """
        INSERT INTO users (id, email) VALUES (1, 'a@example.com'), (2, 'b@example.com');
        INSERT INTO invites (email) VALUES ('a@example.com');
        INSERT INTO feeds (id, url) VALUES (1, 'https://example.com/feed');
        INSERT INTO subscriptions (user_id, feed_id) VALUES (1, 1);
        INSERT INTO items (id, feed_id, dedupe_key) VALUES (1, 1, 'k');
        INSERT INTO items (id, owner_id, dedupe_key, source_item_id)
            VALUES (2, 1, 's', 1);
        INSERT INTO item_states (user_id, item_id) VALUES (1, 1);
        INSERT INTO deliveries (user_id, item_id) VALUES (1, 1);
        INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('t', 1, 0);
        INSERT INTO rate_events (user_id, kind) VALUES (1, 'x');
        INSERT INTO app_state (key, value) VALUES ('k', 'v');
        INSERT INTO deleted_accounts (user_id) VALUES (9);
        """
    )
    yield con
    con.close()


def count(db: sqlite3.Connection, table: str) -> int:
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608


def test_numbering_has_no_gap_or_duplicate() -> None:
    numbers = [int(path.name.split("_")[0]) for path in MIGRATIONS]
    assert numbers == list(range(1, len(MIGRATIONS) + 1))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO users (email) VALUES ('a@example.com')",
        "INSERT INTO invites (email) VALUES ('a@example.com')",
        "INSERT INTO feeds (url) VALUES ('https://example.com/feed')",
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('t', 2, 0)",
        "INSERT INTO subscriptions (user_id, feed_id) VALUES (1, 1)",
        "INSERT INTO items (feed_id, dedupe_key) VALUES (1, 'k')",
        "INSERT INTO items (owner_id, dedupe_key) VALUES (1, 's')",
        "INSERT INTO item_states (user_id, item_id) VALUES (1, 1)",
        "INSERT INTO deliveries (user_id, item_id) VALUES (1, 1)",
        "INSERT INTO app_state (key, value) VALUES ('k', 'w')",
        "INSERT INTO deleted_accounts (user_id) VALUES (9)",
    ],
)
def test_unique(db: sqlite3.Connection, sql: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO users (email) VALUES ('C@example.com')",
        "INSERT INTO users (email) VALUES (' c@example.com')",
        "INSERT INTO invites (email) VALUES ('C@example.com')",
        "INSERT INTO invites (email) VALUES ('c@example.com ')",
        "UPDATE users SET webhook_status = 'bad'",
        "UPDATE users SET locale = 'fr'",
        "UPDATE feeds SET status = 'bad'",
        "UPDATE feeds SET fail_count = -1",
        "UPDATE subscriptions SET notify = 2",
        "UPDATE deliveries SET status = 'bad'",
        "UPDATE deliveries SET attempts = -1",
        "INSERT INTO login_codes"
        " (email_hash, challenge_hash, expires_at, ip_hash, attempts)"
        " VALUES ('e', 'c', 0, 'i', -1)",
        "INSERT INTO items (dedupe_key) VALUES ('n')",
        "INSERT INTO items (feed_id, owner_id, dedupe_key) VALUES (1, 1, 'n')",
        "INSERT INTO items (feed_id, dedupe_key, source_item_id) VALUES (1, 'n', 1)",
    ],
)
def test_check(db: sqlite3.Connection, sql: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        db.execute(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO rate_events (user_id, kind) VALUES (99, 'x')",
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('u', 99, 0)",
        "INSERT INTO subscriptions (user_id, feed_id) VALUES (99, 1)",
        "INSERT INTO subscriptions (user_id, feed_id) VALUES (2, 99)",
        "INSERT INTO items (feed_id, dedupe_key) VALUES (99, 'n')",
        "INSERT INTO items (owner_id, dedupe_key) VALUES (99, 'n')",
        "INSERT INTO items (owner_id, dedupe_key, source_item_id) VALUES (2, 'n', 99)",
        "INSERT INTO item_states (user_id, item_id) VALUES (99, 1)",
        "INSERT INTO item_states (user_id, item_id) VALUES (2, 99)",
        "INSERT INTO deliveries (user_id, item_id) VALUES (99, 1)",
        "INSERT INTO deliveries (user_id, item_id) VALUES (2, 99)",
        "DELETE FROM feeds",  # still subscribed
    ],
)
def test_foreign_key(db: sqlite3.Connection, sql: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute(sql)


def test_saved_urls_are_unique_per_owner_only(db: sqlite3.Connection) -> None:
    db.execute("INSERT INTO items (owner_id, dedupe_key) VALUES (2, 's')")


def test_deleting_a_feed_keeps_saved_copies(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM subscriptions")
    db.execute("DELETE FROM feeds")
    assert db.execute("SELECT id, source_item_id FROM items").fetchall() == [(2, None)]
    assert count(db, "item_states") == 0
    assert count(db, "deliveries") == 0


def test_deleting_a_user_deletes_their_rows(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM users WHERE id = 1")
    for table in (
        "sessions",
        "subscriptions",
        "item_states",
        "deliveries",
        "rate_events",
    ):
        assert count(db, table) == 0, table
    assert db.execute("SELECT id FROM items").fetchall() == [(1,)]


def test_user_ids_are_not_reused(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM users WHERE id = 2")
    cursor = db.execute("INSERT INTO users (email) VALUES ('c@example.com')")
    assert cursor.lastrowid == 3


@pytest.mark.parametrize("table", ["feeds", "items"])
def test_deleted_id_is_not_reused(db: sqlite3.Connection, table: str) -> None:
    insert = {
        "feeds": "INSERT INTO feeds (url) VALUES (?)",
        "items": "INSERT INTO items (feed_id, dedupe_key) VALUES (1, ?)",
    }[table]
    first = db.execute(insert, ("a",)).lastrowid
    db.execute(f"DELETE FROM {table} WHERE id = ?", (first,))  # noqa: S608
    assert db.execute(insert, ("b",)).lastrowid != first


def test_what_was_saved_by_address_becomes_a_link(tmp_path: Path) -> None:
    before = tmp_path / "before"
    before.mkdir()
    for path in MIGRATIONS:
        if path.name < "0005":
            (before / path.name).write_text(path.read_text())
    with closing(connect(tmp_path / "old.db")) as con:
        migrate(con, before)
        con.executescript(
            """
            INSERT INTO users (id, email) VALUES (1, 'a@example.com');
            INSERT INTO feeds (id, url) VALUES (1, 'https://example.com/feed');
            INSERT INTO items (id, feed_id, dedupe_key) VALUES (1, 1, 'post');
            INSERT INTO items (id, owner_id, dedupe_key) VALUES (2, 1, 'direct');
            INSERT INTO items (id, owner_id, dedupe_key, source_item_id)
                VALUES (3, 1, 'copy', 1);
            INSERT INTO items (id, owner_id, dedupe_key, summary)
                VALUES (4, 1, 'orphan', 'text');
            """
        )

        migrate(con)

        rows = con.execute("SELECT id FROM items WHERE is_link = 1").fetchall()
    assert rows == [(2,)]
