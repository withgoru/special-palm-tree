"""Feeds, subscriptions and first collection in SQLite. Callers pass the time."""

import sqlite3
from dataclasses import dataclass

from adapters.db import write
from adapters.delivery_store import queue_new, queue_recent
from core.auth import DAY
from core.delivery import BATCH
from core.items import Row
from core.schedule import INTERVAL, MAX_CRASHES, MAX_FAILURES, MAX_SENT_AGE, retry_delay
from core.subscribe import ADDS_PER_DAY, MAX_FEEDS, MAX_FEEDS_PER_USER

RATE_KIND = "feed_add"
# app_state: when a collection run last reached its end (unix seconds).
COLLECTED_AT = "collected_at"


class Refused(Exception):
    """The message is the error code of the API; details go with it in the answer."""

    def __init__(self, code: str, details: dict[str, int | str] | None = None):
        super().__init__(code)
        self.details = details


@dataclass(frozen=True)
class Subscription:
    id: int
    url: str
    title: str | None
    status: str
    last_error: str | None
    last_success_at: int | None
    notify: bool


@dataclass(frozen=True)
class Claim:
    """A feed taken for one attempt."""

    id: int
    url: str
    initialized_at: int | None  # None: the first-collection rules apply
    etag: str | None
    last_modified: str | None
    failures: int  # including this attempt until it succeeds
    claimed_at: int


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
    queue_recent(con, user_id, feed_id, now)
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


def set_notify(
    con: sqlite3.Connection, user_id: int, feed_id: int, notify: bool
) -> Subscription | None:
    """Off also drops what was waiting. On queues nothing already stored."""
    with write(con):
        con.execute(
            "UPDATE subscriptions SET notify = ? WHERE user_id = ? AND feed_id = ?",
            (notify, user_id, feed_id),
        )
        if not notify:
            con.execute(
                "DELETE FROM deliveries WHERE user_id = ? AND status = 'pending' "
                "AND item_id IN (SELECT id FROM items WHERE feed_id = ?)",
                (user_id, feed_id),
            )
        return subscription(con, user_id, feed_id)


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
    """Mark feeds that kept killing the job before it could save a reason."""
    con.execute(
        "UPDATE feeds SET status = 'error', last_error = 'failed' "
        "WHERE next_fetch_at <= ? "
        "AND ((status = 'pending' AND fail_count >= ?) "
        "OR (status = 'ok' AND fail_count >= ?))",
        (now, MAX_CRASHES, MAX_FAILURES),
    )


def claim_due(con: sqlite3.Connection, now: int) -> Claim | None:
    """Take a due feed, pending ones first, counting the attempt beforehand."""
    with write(con):
        row = con.execute(
            "SELECT id, url, initialized_at, etag, last_modified, fail_count "
            "FROM feeds WHERE status != 'stopped' AND next_fetch_at <= ? "
            "ORDER BY status = 'pending' DESC, next_fetch_at, id LIMIT 1",
            (now,),
        ).fetchone()
        if row is None:
            return None
        con.execute(
            "UPDATE feeds SET next_fetch_at = ?, fail_count = fail_count + 1 "
            "WHERE id = ?",
            (now + retry_delay(row[5]), row[0]),
        )
    return Claim(*row[:5], failures=row[5] + 1, claimed_at=now)


def _succeed(
    con: sqlite3.Connection,
    claim: Claim,
    title: str,
    etag: str | None,
    last_modified: str | None,
    now: int,
) -> bool:
    """False if the feed is gone, stopped, or was reset during the fetch."""
    updated = con.execute(
        "UPDATE feeds SET status = 'ok', title = coalesce(?, title), "
        "etag = ?, last_modified = ?, initialized_at = coalesce(initialized_at, ?), "
        "last_success_at = ?, next_fetch_at = ?, fail_count = 0, last_error = NULL "
        "WHERE id = ? AND status != 'stopped' AND initialized_at IS ?",
        (
            title or None,
            etag,
            last_modified,
            now,
            now,
            claim.claimed_at + INTERVAL,
            claim.id,
            claim.initialized_at,
        ),
    )
    return updated.rowcount == 1


def save_items(
    con: sqlite3.Connection,
    claim: Claim,
    title: str,
    rows: list[Row],
    etag: str | None,
    last_modified: str | None,
    now: int,
    renewed: bool = False,
) -> None:
    """Store a successful collection. Items already stored are left as they are.

    renewed: the feed holds nothing that was seen before, as after an address change.
    """
    with write(con):
        if not _succeed(con, claim, title, etag, last_modified, now):
            return
        (before,) = con.execute("SELECT coalesce(max(id), 0) FROM items").fetchone()
        con.executemany(
            "INSERT INTO items (feed_id, dedupe_key, url, title, summary, "
            "published_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (feed_id, dedupe_key) DO NOTHING",
            [
                (
                    claim.id,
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
        # In this transaction: an item is never stored without its deliveries.
        first = claim.initialized_at is None
        limit = BATCH if first or renewed else None
        since = None if first else now - MAX_SENT_AGE
        queue_new(con, claim.id, before, now, limit, since)


def save_not_modified(
    con: sqlite3.Connection,
    claim: Claim,
    etag: str | None,
    last_modified: str | None,
    now: int,
) -> None:
    """A 304. It keeps the validators that the response did not repeat."""
    _succeed(
        con,
        claim,
        "",
        etag or claim.etag,
        last_modified or claim.last_modified,
        now,
    )


def has_items(con: sqlite3.Connection, feed_id: int) -> bool:
    row = con.execute("SELECT 1 FROM items WHERE feed_id = ? LIMIT 1", (feed_id,))
    return row.fetchone() is not None


def known_keys(con: sqlite3.Connection, feed_id: int, keys: list[str]) -> set[str]:
    marks = ",".join("?" * len(keys))
    rows = con.execute(
        "SELECT dedupe_key FROM items "  # noqa: S608
        f"WHERE feed_id = ? AND dedupe_key IN ({marks})",
        (feed_id, *keys),
    ).fetchall()
    return {row[0] for row in rows}


def stored_today(con: sqlite3.Connection, claim: Claim, now: int) -> int:
    """Items of the last day, without those of the first collection."""
    (count,) = con.execute(
        "SELECT count(*) FROM items WHERE feed_id = ? AND created_at > ?",
        (claim.id, max(now - DAY, claim.initialized_at or 0)),
    ).fetchone()
    return count


def stop(con: sqlite3.Connection, feed_id: int) -> None:
    con.execute(
        "UPDATE feeds SET status = 'stopped', fail_count = 0, last_error = NULL "
        "WHERE id = ?",
        (feed_id,),
    )


def save_failure(
    con: sqlite3.Connection, claim: Claim, code: str, not_before: int
) -> None:
    """Keep the reason. The next attempt was already set when the feed was claimed.

    A first collection shows the error at once, a collected feed after
    MAX_FAILURES in a row.
    """
    error = claim.initialized_at is None or claim.failures >= MAX_FAILURES
    con.execute(
        "UPDATE feeds SET status = CASE WHEN ? THEN 'error' ELSE status END, "
        "last_error = ?, next_fetch_at = max(next_fetch_at, ?) "
        "WHERE id = ? AND status != 'stopped'",
        (error, code, not_before, claim.id),
    )


def record_collected(con: sqlite3.Connection, now: int) -> None:
    con.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (COLLECTED_AT, str(now)),
    )


def last_collected(con: sqlite3.Connection) -> int | None:
    row = con.execute(
        "SELECT value FROM app_state WHERE key = ?", (COLLECTED_AT,)
    ).fetchone()
    return None if row is None else int(row[0])


def last_backed_up(con: sqlite3.Connection) -> int | None:
    """Written by deploy/lib/backup.py after an upload."""
    row = con.execute(
        "SELECT value FROM app_state WHERE key = 'last_backup_at'"
    ).fetchone()
    return None if row is None else int(row[0])
