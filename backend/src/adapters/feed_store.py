"""Feeds, subscriptions and first collection in SQLite. Callers pass the time."""

import sqlite3
from dataclasses import dataclass

from adapters.db import write
from core.auth import DAY
from core.items import Row
from core.subscribe import ADDS_PER_DAY, MAX_FEEDS, MAX_FEEDS_PER_USER

RATE_KIND = "feed_add"
# A first collection that dies this often without a reason is given up.
MAX_CRASHES = 3
# Before the next attempt at a feed whose collection did not finish.
RETRY_SECONDS = 30 * 60


class Refused(Exception):
    """The message is the error code of the API."""


@dataclass(frozen=True)
class Subscription:
    id: int
    url: str
    title: str | None
    status: str
    last_error: str | None
    last_success_at: int | None
    notify: bool


_SELECT = (
    "SELECT feeds.id, url, title, status, last_error, last_success_at, notify "
    "FROM subscriptions JOIN feeds ON feeds.id = subscriptions.feed_id "
    "WHERE user_id = ?"
)


def _subscription(row: tuple[int, str, str, str, str, int, int]) -> Subscription:
    return Subscription(*row[:6], notify=bool(row[6]))


def subscriptions(con: sqlite3.Connection, user_id: int) -> list[Subscription]:
    rows = con.execute(
        f"{_SELECT} ORDER BY subscriptions.created_at, feeds.id", (user_id,)
    ).fetchall()
    return [_subscription(row) for row in rows]


def subscription(
    con: sqlite3.Connection, user_id: int, feed_id: int
) -> Subscription | None:
    rows = con.execute(f"{_SELECT} AND feed_id = ?", (user_id, feed_id)).fetchall()
    return _subscription(rows[0]) if rows else None


def feed_exists(con: sqlite3.Connection, url: str) -> bool:
    return (
        con.execute("SELECT 1 FROM feeds WHERE url = ?", (url,)).fetchone() is not None
    )


def _feed_id(con: sqlite3.Connection, url: str) -> int | None:
    row = con.execute("SELECT id FROM feeds WHERE url = ?", (url,)).fetchone()
    return None if row is None else row[0]


def _check_user(con: sqlite3.Connection, user_id: int, feed_id: int | None) -> None:
    if feed_id is not None and subscription(con, user_id, feed_id):
        raise Refused("already_subscribed")
    (count,) = con.execute(
        "SELECT count(*) FROM subscriptions WHERE user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_FEEDS_PER_USER:
        raise Refused("feed_limit_user")


def _subscribe(
    con: sqlite3.Connection, user_id: int, feed_id: int, now: int
) -> Subscription:
    con.execute(
        "INSERT INTO subscriptions (user_id, feed_id, created_at) VALUES (?, ?, ?)",
        (user_id, feed_id, now),
    )
    added = subscription(con, user_id, feed_id)
    assert added is not None  # noqa: S101
    return added


def reserve(
    con: sqlite3.Connection, user_id: int, url: str, now: int
) -> Subscription | None:
    """Count one addition. Subscribe if the feed is known, else return None."""
    with write(con):
        feed_id = _feed_id(con, url)
        _check_user(con, user_id, feed_id)
        (recent,) = con.execute(
            "SELECT count(*) FROM rate_events "
            "WHERE user_id = ? AND kind = ? AND created_at > ?",
            (user_id, RATE_KIND, now - DAY),
        ).fetchone()
        if recent >= ADDS_PER_DAY:
            raise Refused("rate_limited")
        con.execute(
            "INSERT INTO rate_events (user_id, kind, created_at) VALUES (?, ?, ?)",
            (user_id, RATE_KIND, now),
        )
        return None if feed_id is None else _subscribe(con, user_id, feed_id, now)


def add(
    con: sqlite3.Connection, user_id: int, url: str, title: str, now: int
) -> Subscription:
    """Subscribe after a fetch, creating the feed as pending if it is new."""
    with write(con):
        feed_id = _feed_id(con, url)
        _check_user(con, user_id, feed_id)
        if feed_id is None:
            (count,) = con.execute("SELECT count(*) FROM feeds").fetchone()
            if count >= MAX_FEEDS:
                raise Refused("feed_limit_total")
            row = con.execute(
                "INSERT INTO feeds (url, title, next_fetch_at) VALUES (?, ?, ?) "
                "RETURNING id",
                (url, title or None, now),
            ).fetchall()
            feed_id = int(row[0][0])
        return _subscribe(con, user_id, feed_id, now)


def unsubscribe(con: sqlite3.Connection, user_id: int, feed_id: int) -> bool:
    """Also drop the user's states, and the feed once nobody subscribes to it."""
    with write(con):
        removed = con.execute(
            "DELETE FROM subscriptions WHERE user_id = ? AND feed_id = ?",
            (user_id, feed_id),
        )
        if removed.rowcount == 0:
            return False
        for table in ("item_states", "deliveries"):
            con.execute(
                f"DELETE FROM {table} WHERE user_id = ? "  # noqa: S608
                "AND item_id IN (SELECT id FROM items WHERE feed_id = ?)",
                (user_id, feed_id),
            )
        con.execute(
            "DELETE FROM feeds WHERE id = ? AND NOT EXISTS "
            "(SELECT 1 FROM subscriptions WHERE feed_id = ?)",
            (feed_id, feed_id),
        )
    return True


def resume(
    con: sqlite3.Connection, user_id: int, feed_id: int, now: int
) -> Subscription | None:
    """Collect a stopped feed again from the start, at most once a day."""
    with write(con):
        current = subscription(con, user_id, feed_id)
        if current is None:
            return None
        if current.status != "stopped":
            raise Refused("not_stopped")
        changed = con.execute(
            "UPDATE feeds SET status = 'pending', next_fetch_at = ?, fail_count = 0, "
            "last_error = NULL, etag = NULL, last_modified = NULL, "
            "initialized_at = NULL, resumed_at = ? "
            "WHERE id = ? AND (resumed_at IS NULL OR resumed_at <= ?)",
            (now, now, feed_id, now - DAY),
        )
        if changed.rowcount == 0:
            raise Refused("resume_limited")
        return subscription(con, user_id, feed_id)


def give_up_crashed(con: sqlite3.Connection, now: int) -> None:
    con.execute(
        "UPDATE feeds SET status = 'error', last_error = 'failed' "
        "WHERE status = 'pending' AND fail_count >= ? AND next_fetch_at <= ?",
        (MAX_CRASHES, now),
    )


def claim_pending(con: sqlite3.Connection, now: int) -> tuple[int, str] | None:
    """Take the longest-waiting pending feed, counting the attempt beforehand."""
    with write(con):
        row = con.execute(
            "SELECT id, url FROM feeds WHERE status = 'pending' AND next_fetch_at <= ? "
            "ORDER BY next_fetch_at, id LIMIT 1",
            (now,),
        ).fetchone()
        if row is None:
            return None
        con.execute(
            "UPDATE feeds SET next_fetch_at = ?, fail_count = fail_count + 1 "
            "WHERE id = ?",
            (now + RETRY_SECONDS, row[0]),
        )
    return row[0], row[1]


def save_first(
    con: sqlite3.Connection, feed_id: int, title: str, rows: list[Row], now: int
) -> bool:
    """Store a first collection. False if the feed is no longer waiting for one."""
    with write(con):
        updated = con.execute(
            "UPDATE feeds SET status = 'ok', title = coalesce(?, title), "
            "initialized_at = ?, last_success_at = ?, fail_count = 0, "
            "last_error = NULL WHERE id = ? AND status = 'pending'",
            (title or None, now, now, feed_id),
        )
        if updated.rowcount == 0:
            return False
        con.executemany(
            "INSERT INTO items (feed_id, dedupe_key, url, title, summary, "
            "published_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (feed_id, dedupe_key) DO NOTHING",
            [
                (
                    feed_id,
                    row.dedupe_key,
                    row.url,
                    row.title,
                    row.summary,
                    row.published_at,
                    now,
                )
                for row in rows
            ],
        )
    return True


def save_failure(con: sqlite3.Connection, feed_id: int, code: str) -> None:
    con.execute(
        "UPDATE feeds SET status = 'error', last_error = ? "
        "WHERE id = ? AND status = 'pending'",
        (code, feed_id),
    )
