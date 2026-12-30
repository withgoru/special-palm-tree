"""The item list and read states in SQLite. Callers pass the time.

Every statement starts from the user's subscriptions, so no other item is reached.
"""

import sqlite3
from dataclasses import dataclass

from adapters.db import write

PAGE_SIZE = 30
# The list shows one line of it.
SUMMARY_CHARS = 200


@dataclass(frozen=True)
class Item:
    id: int
    feed_id: int
    source: str  # the title of the feed, or its address
    url: str
    title: str
    summary: str
    time: int  # published_at, else when it was stored
    read: bool


# (time, id) of the last item of a page.
Cursor = tuple[int, int]

_TIME = "coalesce(items.published_at, items.created_at)"
# A row with no content only marks a seen item (design.md 3).
_SHOWN = "(items.url <> '' OR items.title <> '' OR items.summary <> '')"
# Takes the user id.
_READ = (
    "EXISTS (SELECT 1 FROM item_states WHERE item_states.user_id = ? "
    "AND item_states.item_id = items.id AND item_states.read_at IS NOT NULL)"
)


def _scope(user_id: int, feed_id: int | None) -> tuple[str, list[int]]:
    if feed_id is None:
        return "subscriptions.user_id = ?", [user_id]
    return "subscriptions.user_id = ? AND subscriptions.feed_id = ?", [user_id, feed_id]


def page(
    con: sqlite3.Connection,
    user_id: int,
    unread_only: bool,
    feed_id: int | None,
    after: Cursor | None,
    size: int = PAGE_SIZE,
) -> tuple[list[Item], Cursor | None]:
    """The newest items after the cursor, and the cursor of the next page."""
    conditions = ["items.feed_id = subscriptions.feed_id", _SHOWN]
    inner: list[int] = []
    if after is not None:
        time, item_id = after
        # The first condition alone bounds the index range.
        conditions.append(f"{_TIME} <= ? AND ({_TIME} < ? OR items.id < ?)")
        inner += [time, time, item_id]
    if unread_only:
        conditions.append(f"NOT {_READ}")
        inner.append(user_id)
    where, scope = _scope(user_id, feed_id)
    # One more than a page tells whether another page follows. Each feed gives at
    # most that many from its index, so the sort below stays small.
    limit = size + 1
    rows = con.execute(
        "SELECT items.id, items.feed_id, coalesce(feeds.title, feeds.url), "  # noqa: S608
        "items.url, items.title, substr(items.summary, 1, ?), "
        f"{_TIME} AS time, {_READ} "
        "FROM subscriptions "
        "JOIN feeds ON feeds.id = subscriptions.feed_id "
        "JOIN items ON items.id IN ("
        f"SELECT items.id FROM items WHERE {' AND '.join(conditions)} "
        f"ORDER BY {_TIME} DESC, items.id DESC LIMIT ?) "
        f"WHERE {where} ORDER BY time DESC, items.id DESC LIMIT ?",
        (SUMMARY_CHARS, user_id, *inner, limit, *scope, limit),
    ).fetchall()
    items = [Item(*row[:7], read=bool(row[7])) for row in rows[:size]]
    more = len(rows) > size
    return items, (items[-1].time, items[-1].id) if more else None


def unread_count(con: sqlite3.Connection, user_id: int, feed_id: int | None) -> int:
    where, scope = _scope(user_id, feed_id)
    (count,) = con.execute(
        "SELECT count(*) FROM subscriptions "  # noqa: S608
        "JOIN items ON items.feed_id = subscriptions.feed_id "
        f"WHERE {where} AND {_SHOWN} AND NOT {_READ}",
        (*scope, user_id),
    ).fetchone()
    return count


def set_read(
    con: sqlite3.Connection, user_id: int, item_id: int, read: bool, now: int
) -> bool:
    """False if the item is not one of the user's."""
    with write(con):
        found = con.execute(
            "SELECT 1 FROM items "  # noqa: S608
            "JOIN subscriptions ON subscriptions.feed_id = items.feed_id "
            f"WHERE items.id = ? AND subscriptions.user_id = ? AND {_SHOWN}",
            (item_id, user_id),
        ).fetchone()
        if found is None:
            return False
        if read:
            con.execute(
                "INSERT INTO item_states (user_id, item_id, read_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id, item_id) "
                "DO UPDATE SET read_at = coalesce(read_at, excluded.read_at)",
                (user_id, item_id, now),
            )
        else:
            con.execute(
                "DELETE FROM item_states WHERE user_id = ? AND item_id = ?",
                (user_id, item_id),
            )
    return True


def read_all(
    con: sqlite3.Connection,
    user_id: int,
    feed_id: int | None,
    before: int,
    now: int,
) -> None:
    """Mark what was stored up to `before` as read, in one statement."""
    where, scope = _scope(user_id, feed_id)
    con.execute(
        "INSERT INTO item_states (user_id, item_id, read_at) "  # noqa: S608
        "SELECT subscriptions.user_id, items.id, ? FROM subscriptions "
        "JOIN items ON items.feed_id = subscriptions.feed_id "
        f"WHERE {where} AND {_SHOWN} AND items.created_at <= ? "
        "ON CONFLICT (user_id, item_id) "
        "DO UPDATE SET read_at = excluded.read_at WHERE read_at IS NULL",
        (now, *scope, before),
    )
