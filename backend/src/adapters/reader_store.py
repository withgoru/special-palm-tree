"""What the page relay reads and counts in SQLite. Callers pass the time."""

import sqlite3

from adapters.db import write
from adapters.feed_store import Refused
from core.reader import (
    HOUR,
    READS_PER_DAY,
    READS_PER_DAY_TOTAL,
    READS_PER_HOUR,
    WINDOW,
)

RATE_KIND = "reader_fetch"


def reserve(
    con: sqlite3.Connection, user_id: int, item_id: int, now: int
) -> str | None:
    """Count one fetch and return the address of the item.

    None, and nothing counted, if the item is not a saved one of the user's or a post
    of their feeds, or has no address.
    """
    with write(con):
        row = con.execute(
            "SELECT url FROM items WHERE id = ? AND url <> '' AND (owner_id = ? "
            "OR EXISTS (SELECT 1 FROM subscriptions "
            "WHERE subscriptions.feed_id = items.feed_id "
            "AND subscriptions.user_id = ?))",
            (item_id, user_id, user_id),
        ).fetchone()
        if row is None:
            return None
        (hour, day) = con.execute(
            "SELECT count(*) FILTER (WHERE created_at > ?), count(*) "
            "FROM rate_events WHERE user_id = ? AND kind = ? AND created_at > ?",
            (now - HOUR, user_id, RATE_KIND, now - WINDOW),
        ).fetchone()
        (total,) = con.execute(
            "SELECT count(*) FROM rate_events WHERE kind = ? AND created_at > ?",
            (RATE_KIND, now - WINDOW),
        ).fetchone()
        if (
            hour >= READS_PER_HOUR
            or day >= READS_PER_DAY
            or total >= READS_PER_DAY_TOTAL
        ):
            raise Refused("rate_limited")
        con.execute(
            "INSERT INTO rate_events (user_id, kind, created_at) VALUES (?, ?, ?)",
            (user_id, RATE_KIND, now),
        )
    return row[0]
