import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from adapters import retention
from adapters.config import Settings
from adapters.db import connect, migrate, write
from adapters.feed_store import known_keys
from adapters.item_store import page
from adapters.retention import (
    CLEANED_AT,
    KEEP_ANY,
    KEEP_DELETED,
    KEEP_READ,
    clean_up,
)
from adapters.services import Reply
from core.auth import DAY
from core.fetch import Page
from job import work

NOW = 1_000 * DAY


class Db:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(connect(path)) as con:
            migrate(con)

    def sql(self, query: str, *values: object) -> list[tuple[object, ...]]:
        with closing(connect(self.path)) as con:
            return con.execute(query, values).fetchall()

    def feed(self, *users: int) -> None:
        self.sql("INSERT INTO feeds (id, url) VALUES (1, 'https://example.com/feed')")
        for user in users:
            self.sql(
                "INSERT INTO users (id, email) VALUES (?, ?)",
                user,
                f"u{user}@example.com",
            )
            self.sql("INSERT INTO subscriptions (user_id, feed_id) VALUES (?, 1)", user)

    def post(self, item: int, age: int, *read_by: int) -> None:
        self.sql(
            "INSERT INTO items (id, feed_id, dedupe_key, url, title, summary, "
            "created_at) VALUES (?, 1, ?, 'https://example.com/a', 't', 's', ?)",
            item,
            f"k{item}",
            NOW - age,
        )
        for user in read_by:
            self.sql("INSERT INTO item_states VALUES (?, ?, ?)", user, item, NOW)

    def kept(self) -> list[object]:
        return [
            row[0]
            for row in self.sql("SELECT id FROM items WHERE title <> '' ORDER BY id")
        ]

    def clean(self, now: int = NOW) -> str:
        return clean_up(self.path, lambda: now)


@pytest.fixture
def db(tmp_path: Path) -> Db:
    return Db(tmp_path / "app.db")


def test_blanks_posts_by_age_and_read_state(db: Db) -> None:
    db.feed(1, 2)
    db.post(1, KEEP_READ, 1, 2)
    db.post(2, KEEP_READ - 1, 1, 2)
    db.post(3, KEEP_READ, 1)
    db.post(4, KEEP_ANY - 1)
    db.post(5, KEEP_ANY)
    # A row of a state without a time is not a read.
    db.post(6, KEEP_READ, 1)
    db.sql("INSERT INTO item_states VALUES (2, 6, NULL)")

    assert db.clean() == " blanked=2"

    assert db.kept() == [2, 3, 4, 6]
    assert db.sql(
        "SELECT url, title, summary, dedupe_key, created_at FROM items WHERE id = 5"
    ) == [("", "", "", "k5", NOW - KEEP_ANY)]
    # Still a seen item, and not listed.
    with closing(connect(db.path)) as con:
        assert known_keys(con, 1, ["k1", "k5", "new"]) == {"k1", "k5"}
        assert {item.id for item in page(con, 1, "all", None, None)[0]} == {2, 3, 4, 6}


def test_a_feed_without_subscribers_waits_the_longer_time(db: Db) -> None:
    db.feed()
    db.post(1, KEEP_ANY - 1)
    db.post(2, KEEP_ANY)

    db.clean()

    assert db.kept() == [1]


def test_never_touches_saved_items(db: Db) -> None:
    db.feed(1)
    db.post(1, KEEP_ANY, 1)
    for item, source in ((2, None), (3, 1)):
        db.sql(
            "INSERT INTO items (id, owner_id, dedupe_key, url, title, summary, "
            "created_at, source_item_id) VALUES (?, 1, ?, 'u', 't', 's', 0, ?)",
            item,
            f"s{item}",
            source,
        )
        db.sql("INSERT INTO item_states VALUES (1, ?, 0)", item)
        db.sql(
            "INSERT INTO deliveries (user_id, item_id) VALUES (1, ?)",
            item,
        )
    saved = "SELECT * FROM items WHERE owner_id IS NOT NULL ORDER BY id"
    before = db.sql(saved)

    db.clean()

    assert db.sql(saved) == before
    assert db.sql("SELECT item_id FROM deliveries ORDER BY item_id") == [(2,), (3,)]
    # The copy shows in "all" once its original is empty.
    with closing(connect(db.path)) as con:
        assert {item.id for item in page(con, 1, "all", None, None)[0]} == {2, 3}


def test_drops_only_pending_deliveries_of_blanked_posts(db: Db) -> None:
    db.feed(1, 2, 3)
    db.post(1, KEEP_ANY)
    db.post(2, DAY)
    for user, status in ((1, "pending"), (2, "sent"), (3, "failed")):
        db.sql(
            "INSERT INTO deliveries (user_id, item_id, status) VALUES (?, 1, ?)",
            user,
            status,
        )
    db.sql("INSERT INTO deliveries (user_id, item_id) VALUES (1, 2)")

    db.clean()

    assert db.sql(
        "SELECT item_id, status FROM deliveries ORDER BY item_id, user_id"
    ) == [(1, "sent"), (1, "failed"), (2, "pending")]


def test_purges_expired_rows_only(db: Db) -> None:
    db.feed(1)
    for name, expires in (("old", NOW), ("live", NOW + 1)):
        db.sql("INSERT INTO sessions VALUES (?, 1, ?, 0)", name, expires)
    for name, created in (("old", NOW - DAY), ("live", NOW - DAY + 1)):
        db.sql(
            "INSERT INTO login_codes (email_hash, challenge_hash, expires_at, "
            "created_at, ip_hash) VALUES (?, 'c', 0, ?, 'i')",
            name,
            created,
        )
        db.sql("INSERT INTO rate_events VALUES (1, ?, ?)", name, created)
    for user, deleted in ((7, NOW - KEEP_DELETED), (8, NOW - KEEP_DELETED + 1)):
        db.sql("INSERT INTO deleted_accounts VALUES (?, ?)", user, deleted)

    assert db.clean() == " purged=4"

    assert db.sql("SELECT token_hash FROM sessions") == [("live",)]
    assert db.sql("SELECT email_hash FROM login_codes") == [("live",)]
    assert db.sql("SELECT kind FROM rate_events") == [("live",)]
    assert db.sql("SELECT user_id FROM deleted_accounts") == [(8,)]
    assert db.sql("SELECT count(*) FROM users") == [(1,)]


def test_spreads_a_backlog_over_runs_then_waits_a_day(
    db: Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(retention, "BATCH", 2)
    db.feed(1)
    for item in range(1, 6):
        db.post(item, KEEP_ANY)
    marker = "SELECT value FROM app_state WHERE key = ?"

    assert db.clean() == " blanked=2"
    assert db.clean(NOW + 60) == " blanked=2"
    assert db.sql(marker, CLEANED_AT) == []
    assert db.clean(NOW + 120) == " blanked=1"
    assert db.sql(marker, CLEANED_AT) == [(str(NOW + 120),)]

    db.post(6, KEEP_ANY)
    assert db.clean(NOW + 119 + DAY) == ""
    assert db.kept() == [6]
    assert db.clean(NOW + 120 + DAY) == " blanked=1"


def test_the_job_cleans_up_and_survives_a_failure(
    db: Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fetch(url: str, **_: object) -> Page:
        return Page(url, b"<rss/>")

    async def send(url: str, body: bytes) -> Reply:
        return Reply(204, b"")

    def run() -> str:
        settings = Settings(database_path=db.path, service_domain="")
        return asyncio.run(work(settings, fetch, send, fetch, lambda: NOW))

    db.feed(1)
    db.sql("UPDATE feeds SET next_fetch_at = ?", NOW + 1)
    db.post(1, KEEP_ANY)

    assert run() == "job status=ok feeds=0 failed=0 blanked=1"

    def broken(*_: object) -> str:
        raise RuntimeError

    monkeypatch.setattr("job.clean_up", broken)
    assert run() == "job status=ok feeds=0 failed=0 cleanup_error=failed"


def test_searches_without_the_write_lock_and_checks_again(
    db: Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.feed(1)
    for item in (1, 2, 3):
        db.post(item, KEEP_READ, 1)
    db.post(4, KEEP_READ, 1)
    for item in (2, 4):
        db.sql(
            "INSERT INTO deliveries (user_id, item_id, status) "
            "VALUES (1, ?, 'pending')",
            item,
        )
    search = retention._old_posts  # pyright: ignore[reportPrivateUsage]

    def search_then_write(con: sqlite3.Connection, now: int) -> list[int]:
        found = search(con, now)
        assert not con.in_transaction
        # Another writer gets in, and changes what the search saw.
        with closing(connect(db.path)) as other:
            other.execute("PRAGMA busy_timeout = 0")
            with write(other):
                other.execute("UPDATE item_states SET read_at = NULL WHERE item_id = 2")
        return found

    monkeypatch.setattr(retention, "_old_posts", search_then_write)

    assert db.clean() == " blanked=3"

    assert db.kept() == [2]
    # Only a blanked post loses its pending delivery.
    assert db.sql("SELECT item_id FROM deliveries") == [(2,)]


def test_a_full_batch_is_not_the_end_of_the_day(
    db: Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.feed(1)
    db.post(1, KEEP_READ, 1)
    db.post(2, KEEP_READ, 1)
    monkeypatch.setattr(retention, "BATCH", 1)
    search = retention._old_posts  # pyright: ignore[reportPrivateUsage]

    def lose_it(con: sqlite3.Connection, now: int) -> list[int]:
        found = search(con, now)
        db.sql("UPDATE item_states SET read_at = NULL WHERE item_id = ?", found[0])
        return found

    monkeypatch.setattr(retention, "_old_posts", lose_it)

    db.clean()

    assert db.sql("SELECT * FROM app_state WHERE key = ?", CLEANED_AT) == []
