"""Memos and reminders of links in SQLite. Callers pass the time.

A reminder is claimed before it is sent, as a delivery is (delivery_store.py).
"""

import sqlite3
from dataclasses import dataclass

from adapters.db import write
from core.delivery import ALONE_AFTER, BATCH, MAX_ATTEMPTS, Post, retry_delay
from core.reminder import DEFAULT_ZONE, today

# Takes the user id of the item's owner.
_UNREAD = (
    "NOT EXISTS (SELECT 1 FROM item_states WHERE item_states.user_id = items.owner_id "
    "AND item_states.item_id = items.id AND item_states.read_at IS NOT NULL)"
)


class PastDate(Exception):
    pass


@dataclass(frozen=True)
class Preferences:
    """When the reminders of a user go out, and whether they can."""

    time_zone: str | None
    minute: int
    connected: bool  # a webhook that can be sent to
    waiting: bool  # a reminder is still to come


def preferences(con: sqlite3.Connection, user_id: int) -> Preferences:
    zone, minute, connected, waiting = con.execute(
        "SELECT time_zone, remind_minute, "
        "webhook_status = 'ok' AND webhook_enc IS NOT NULL, "
        "EXISTS (SELECT 1 FROM reminders JOIN items ON items.id = reminders.item_id "
        "WHERE items.owner_id = users.id AND reminders.status = 'waiting') "
        "FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return Preferences(zone, minute, bool(connected), bool(waiting))


def set_preferences(
    con: sqlite3.Connection, user_id: int, minute: int, time_zone: str
) -> None:
    con.execute(
        "UPDATE users SET remind_minute = ?, time_zone = ? WHERE id = ?",
        (minute, time_zone, user_id),
    )


@dataclass(frozen=True)
class Note:
    memo: str
    remind_on: str | None
    status: str | None  # of the reminder
    read: bool


def save_note(
    con: sqlite3.Connection,
    user_id: int,
    item_id: int,
    memo: str,
    remind_on: str | None,
    time_zone: str | None,
    now: int,
) -> Note | None:
    """Store the memo and the date of a link. None if it is not the user's link.

    Only a changed date does anything to the reminder: a new one waits again and
    turns the link unread. time_zone is taken only by a user who has none yet.
    PastDate for a new date that is over.
    """
    with write(con):
        row = con.execute(
            "SELECT reminders.on_date, users.time_zone FROM items "
            "JOIN users ON users.id = items.owner_id "
            "LEFT JOIN reminders ON reminders.item_id = items.id "
            "WHERE items.id = ? AND items.owner_id = ? AND items.is_link = 1",
            (item_id, user_id),
        ).fetchone()
        if row is None:
            return None
        previous, zone = row
        con.execute("UPDATE items SET memo = ? WHERE id = ?", (memo, item_id))
        if remind_on is None:
            con.execute("DELETE FROM reminders WHERE item_id = ?", (item_id,))
        elif remind_on != previous:
            if zone is None and time_zone is not None:
                zone = time_zone
                con.execute(
                    "UPDATE users SET time_zone = ? WHERE id = ?", (zone, user_id)
                )
            if remind_on < today(now, zone or DEFAULT_ZONE):
                raise PastDate
            con.execute(
                "INSERT INTO reminders (item_id, on_date) VALUES (?, ?) "
                "ON CONFLICT (item_id) DO UPDATE SET on_date = excluded.on_date, "
                "status = 'waiting', attempts = 0, next_attempt_at = 0",
                (item_id, remind_on),
            )
            con.execute(
                "DELETE FROM item_states WHERE user_id = ? AND item_id = ?",
                (user_id, item_id),
            )
        note = con.execute(
            "SELECT items.memo, reminders.on_date, reminders.status, "  # noqa: S608
            f"NOT {_UNREAD} FROM items "
            "LEFT JOIN reminders ON reminders.item_id = items.id WHERE items.id = ?",
            (item_id,),
        ).fetchone()
    return Note(note[0], note[1], note[2], bool(note[3]))


@dataclass(frozen=True)
class Waiting:
    """A reminder that may be due."""

    item_id: int
    user_id: int
    on_date: str
    attempts: int
    next_attempt_at: int
    read: int  # 0 or 1
    time_zone: str | None
    minute: int
    webhook_enc: str | None
    webhook_status: str
    blocked_until: int
    locale: str


def waiting(con: sqlite3.Connection, latest: str) -> list[Waiting]:
    """Those dated up to `latest`, the longest waiting first."""
    rows = con.execute(
        "SELECT reminders.item_id, users.id, reminders.on_date, reminders.attempts, "  # noqa: S608
        f"reminders.next_attempt_at, NOT {_UNREAD}, users.time_zone, "
        "users.remind_minute, users.webhook_enc, users.webhook_status, "
        "coalesce(users.webhook_blocked_until, 0), users.locale "
        "FROM reminders JOIN items ON items.id = reminders.item_id "
        "JOIN users ON users.id = items.owner_id "
        "WHERE reminders.status = 'waiting' AND reminders.on_date <= ? "
        "ORDER BY reminders.next_attempt_at, reminders.item_id",
        (latest,),
    ).fetchall()
    return [Waiting(*row) for row in rows]


def close(con: sqlite3.Connection, rows: list[Waiting], status: str) -> None:
    """End them without a send. One whose date changed meanwhile is left alone."""
    con.executemany(
        "UPDATE reminders SET status = ? "
        "WHERE item_id = ? AND on_date = ? AND status = 'waiting'",
        [(status, row.item_id, row.on_date) for row in rows],
    )


@dataclass(frozen=True)
class Claimed:
    item_id: int
    on_date: str
    attempts: int  # before this one
    next_attempt_at: int  # before this one
    post: Post


def claim(con: sqlite3.Connection, rows: list[Waiting], now: int) -> list[Claimed]:
    """Count an attempt for up to BATCH reminders of one user.

    What was read, moved, deleted or given another webhook meanwhile is left out.
    """
    claimed: list[Claimed] = []
    with write(con):
        for row in rows[:BATCH]:
            found = con.execute(
                "SELECT items.url, items.title, items.summary, items.memo "  # noqa: S608
                "FROM reminders JOIN items ON items.id = reminders.item_id "
                "JOIN users ON users.id = items.owner_id "
                "WHERE reminders.item_id = ? AND reminders.on_date = ? "
                "AND reminders.status = 'waiting' AND users.webhook_enc IS ? "
                f"AND users.webhook_status = 'ok' AND {_UNREAD}",
                (row.item_id, row.on_date, row.webhook_enc),
            ).fetchone()
            if found is None:
                continue
            url, title, summary, memo = found
            post = Post(url, title, summary, "", True, True, memo)
            claimed.append(
                Claimed(
                    row.item_id, row.on_date, row.attempts, row.next_attempt_at, post
                )
            )
            # One that Discord refuses must not take the others down with it.
            if row.attempts >= ALONE_AFTER:
                break
        con.executemany(
            "UPDATE reminders SET attempts = ?, next_attempt_at = ? WHERE item_id = ?",
            [
                (c.attempts + 1, now + retry_delay(c.attempts + 1), c.item_id)
                for c in claimed
            ],
        )
    return claimed


def mark_sent(con: sqlite3.Connection, rows: list[Claimed]) -> None:
    con.executemany(
        "UPDATE reminders SET status = 'sent' "
        "WHERE item_id = ? AND on_date = ? AND status = 'waiting'",
        [(row.item_id, row.on_date) for row in rows],
    )


def mark_failed(con: sqlite3.Connection, rows: list[Claimed]) -> None:
    """The next attempt was set by the claim: only the last one changes anything."""
    con.executemany(
        "UPDATE reminders SET status = 'missed' "
        "WHERE item_id = ? AND on_date = ? AND status = 'waiting' AND attempts >= ?",
        [(row.item_id, row.on_date, MAX_ATTEMPTS) for row in rows],
    )


def _unclaim(con: sqlite3.Connection, rows: list[Claimed]) -> None:
    con.executemany(
        "UPDATE reminders SET attempts = ?, next_attempt_at = ? "
        "WHERE item_id = ? AND on_date = ? AND status = 'waiting'",
        [(r.attempts, r.next_attempt_at, r.item_id, r.on_date) for r in rows],
    )


def block(
    con: sqlite3.Connection,
    user_id: int,
    webhook_enc: str | None,
    rows: list[Claimed],
    until: int,
) -> None:
    """A 429, which is not counted. It holds the other sends to that webhook too."""
    with write(con):
        con.execute(
            "UPDATE users SET webhook_blocked_until = ? "
            "WHERE id = ? AND webhook_enc IS ?",
            (until, user_id, webhook_enc),
        )
        _unclaim(con, rows)


def invalidate(
    con: sqlite3.Connection,
    user_id: int,
    webhook_enc: str | None,
    rows: list[Claimed],
) -> None:
    """Discord no longer knows the webhook: what was due is over. Unless another
    was saved meanwhile, which then gets it."""
    with write(con):
        changed = con.execute(
            "UPDATE users SET webhook_status = 'invalid' "
            "WHERE id = ? AND webhook_enc IS ?",
            (user_id, webhook_enc),
        )
        if changed.rowcount == 0:
            _unclaim(con, rows)
            return
        con.execute(
            "DELETE FROM deliveries WHERE user_id = ? AND status = 'pending'",
            (user_id,),
        )
        con.executemany(
            "UPDATE reminders SET status = 'missed' "
            "WHERE item_id = ? AND on_date = ? AND status = 'waiting'",
            [(row.item_id, row.on_date) for row in rows],
        )
