"""Pending Discord deliveries in SQLite. Callers pass the time.

A delivery is claimed before it is sent: the attempt is counted and the next one set,
so a run that dies cannot repeat it at once or for ever.
"""

import sqlite3
from dataclasses import dataclass

from adapters.db import write
from core.delivery import ALONE_AFTER, BATCH, MAX_ATTEMPTS, Post, retry_delay

# A row with no content only marks a seen item (design.md 3).
_CONTENT = "(items.url <> '' OR items.title <> '' OR items.summary <> '')"
# Takes the current time.
_OPEN = (
    "users.webhook_status = 'ok' AND users.webhook_enc IS NOT NULL "
    "AND coalesce(users.webhook_blocked_until, 0) <= ?"
)


@dataclass(frozen=True)
class Candidate:
    """A user with something due, and the group to send first."""

    user_id: int
    webhook_enc: str
    locale: str
    feed_id: int | None  # None: saved URLs


@dataclass(frozen=True)
class Claimed:
    item_id: int
    post: Post
    attempts: int  # before this one
    next_attempt_at: int  # before this one


def queue_new(
    con: sqlite3.Connection,
    feed_id: int,
    after_id: int,
    now: int,
    limit: int | None = None,
    since: int | None = None,
) -> None:
    """Queue the feed's items above `after_id` for who wants them.

    Call inside the transaction that stored them. limit keeps the most recent, which
    a first collection stores last. since leaves out items dated before it.
    """
    con.execute(
        "INSERT INTO deliveries (user_id, item_id, next_attempt_at) "  # noqa: S608
        "SELECT subscriptions.user_id, recent.id, ? FROM subscriptions "
        "JOIN users ON users.id = subscriptions.user_id "
        "CROSS JOIN (SELECT id FROM items "
        f"WHERE feed_id = ? AND id > ? AND {_CONTENT} "
        "AND (? IS NULL OR published_at IS NULL OR published_at >= ?) "
        "ORDER BY id DESC LIMIT ?) AS recent "
        "WHERE subscriptions.feed_id = ? AND subscriptions.notify = 1 "
        "AND users.webhook_status = 'ok' "
        "ON CONFLICT (user_id, item_id) DO NOTHING",
        (
            now,
            feed_id,
            after_id,
            since,
            since,
            -1 if limit is None else limit,
            feed_id,
        ),
    )


def queue_recent(con: sqlite3.Connection, user_id: int, feed_id: int, now: int) -> None:
    """Queue the last stored items of a feed for a new subscriber."""
    con.execute(
        "INSERT INTO deliveries (user_id, item_id, next_attempt_at) "  # noqa: S608
        "SELECT subscriptions.user_id, items.id, ? FROM subscriptions "
        "JOIN users ON users.id = subscriptions.user_id "
        "JOIN items ON items.feed_id = subscriptions.feed_id "
        "WHERE subscriptions.user_id = ? AND subscriptions.feed_id = ? "
        "AND subscriptions.notify = 1 AND users.webhook_status = 'ok' "
        f"AND {_CONTENT} "
        "ORDER BY coalesce(items.published_at, items.created_at) DESC, items.id DESC "
        "LIMIT ? "
        "ON CONFLICT (user_id, item_id) DO NOTHING",
        (now, user_id, feed_id, BATCH),
    )


def queue_saved(con: sqlite3.Connection, user_id: int, item_id: int, now: int) -> None:
    """Queue a direct save for its owner. Call in the transaction that stored it."""
    con.execute(
        "INSERT INTO deliveries (user_id, item_id, next_attempt_at) "
        "SELECT id, ?, ? FROM users WHERE id = ? AND webhook_status = 'ok'",
        (item_id, now, user_id),
    )


def give_up(con: sqlite3.Connection, now: int) -> None:
    """Deliveries whose last attempt ended without a recorded result."""
    con.execute(
        "UPDATE deliveries SET status = 'failed' "
        "WHERE status = 'pending' AND attempts >= ? AND next_attempt_at <= ?",
        (MAX_ATTEMPTS, now),
    )


def candidates(con: sqlite3.Connection, now: int) -> list[Candidate]:
    """One group per user who can be sent to, the longest waiting first."""
    rows = con.execute(
        "SELECT user_id, webhook_enc, locale, feed_id FROM ("  # noqa: S608
        "SELECT deliveries.user_id, users.webhook_enc, users.locale, items.feed_id, "
        "deliveries.next_attempt_at, deliveries.item_id, row_number() OVER ("
        "PARTITION BY deliveries.user_id "
        "ORDER BY deliveries.next_attempt_at, deliveries.item_id) AS position "
        "FROM deliveries "
        "JOIN users ON users.id = deliveries.user_id "
        "JOIN items ON items.id = deliveries.item_id "
        "WHERE deliveries.status = 'pending' AND deliveries.next_attempt_at <= ? "
        f"AND {_OPEN} AND {_CONTENT}) "
        "WHERE position = 1 ORDER BY next_attempt_at, item_id",
        (now, now),
    ).fetchall()
    return [Candidate(*row) for row in rows]


def claim(con: sqlite3.Connection, to: Candidate, now: int) -> list[Claimed]:
    """Count an attempt for up to BATCH items of the group, oldest item first."""
    with write(con):
        rows = con.execute(
            "SELECT items.id, items.url, items.title, items.summary, "  # noqa: S608
            "coalesce(feeds.title, ''), items.feed_id IS NULL, deliveries.attempts, "
            "deliveries.next_attempt_at "
            "FROM deliveries "
            "JOIN users ON users.id = deliveries.user_id "
            "JOIN items ON items.id = deliveries.item_id "
            "LEFT JOIN feeds ON feeds.id = items.feed_id "
            "WHERE deliveries.user_id = ? AND deliveries.status = 'pending' "
            "AND deliveries.next_attempt_at <= ? AND items.feed_id IS ? "
            f"AND users.webhook_enc IS ? AND {_OPEN} AND {_CONTENT} "
            "ORDER BY deliveries.next_attempt_at, items.id LIMIT ?",
            (to.user_id, now, to.feed_id, to.webhook_enc, now, BATCH),
        ).fetchall()
        if rows and rows[0][6] >= ALONE_AFTER:
            rows = rows[:1]
        claimed = [
            Claimed(row[0], Post(*row[1:5], saved=bool(row[5])), row[6], row[7])
            for row in sorted(rows)
        ]
        con.executemany(
            "UPDATE deliveries SET attempts = ?, next_attempt_at = ? "
            "WHERE user_id = ? AND item_id = ?",
            [
                (
                    row.attempts + 1,
                    now + retry_delay(row.attempts + 1),
                    to.user_id,
                    row.item_id,
                )
                for row in claimed
            ],
        )
    return claimed


def mark_sent(
    con: sqlite3.Connection, to: Candidate, rows: list[Claimed], now: int
) -> None:
    with write(con):
        con.executemany(
            "UPDATE deliveries SET status = 'sent', sent_at = ? "
            "WHERE user_id = ? AND item_id = ? AND status = 'pending'",
            [(now, to.user_id, row.item_id) for row in rows],
        )
        con.execute(
            "UPDATE subscriptions SET first_sent_at = coalesce(first_sent_at, ?) "
            "WHERE user_id = ? AND feed_id = ?",
            (now, to.user_id, to.feed_id),
        )


def mark_failed(
    con: sqlite3.Connection, to: Candidate, rows: list[Claimed], now: int
) -> None:
    """The next attempt was set by the claim: only the last one changes anything."""
    con.executemany(
        "UPDATE deliveries SET status = 'failed' "
        "WHERE user_id = ? AND item_id = ? AND status = 'pending' AND attempts >= ?",
        [(to.user_id, row.item_id, MAX_ATTEMPTS) for row in rows],
    )


def _unclaim(con: sqlite3.Connection, user_id: int, rows: list[Claimed]) -> None:
    con.executemany(
        "UPDATE deliveries SET attempts = ?, next_attempt_at = ? "
        "WHERE user_id = ? AND item_id = ? AND status = 'pending'",
        [(row.attempts, row.next_attempt_at, user_id, row.item_id) for row in rows],
    )


def block(
    con: sqlite3.Connection, to: Candidate, rows: list[Claimed], until: int
) -> None:
    """A 429. It is not counted, and a webhook saved meanwhile is not held back."""
    with write(con):
        held = con.execute(
            "UPDATE users SET webhook_blocked_until = ? "
            "WHERE id = ? AND webhook_enc IS ?",
            (until, to.user_id, to.webhook_enc),
        )
        _unclaim(con, to.user_id, rows)
        # Back of the line, so a user who is often limited does not starve others.
        if held.rowcount:
            con.executemany(
                "UPDATE deliveries SET next_attempt_at = ? "
                "WHERE user_id = ? AND item_id = ? AND status = 'pending'",
                [(until, to.user_id, row.item_id) for row in rows],
            )


def invalidate(con: sqlite3.Connection, to: Candidate, rows: list[Claimed]) -> bool:
    """Discord no longer knows the webhook. False if another was saved meanwhile:
    then nothing is dropped, and the items go to the new one."""
    with write(con):
        changed = con.execute(
            "UPDATE users SET webhook_status = 'invalid' "
            "WHERE id = ? AND webhook_enc IS ?",
            (to.user_id, to.webhook_enc),
        )
        if changed.rowcount == 0:
            _unclaim(con, to.user_id, rows)
            return False
        con.execute(
            "DELETE FROM deliveries WHERE user_id = ? AND status = 'pending'",
            (to.user_id,),
        )
    return True
