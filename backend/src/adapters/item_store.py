"""The item list and read states in SQLite. Callers pass the time.

Every statement starts from the user's subscriptions or their saved items, so no
other item is reached.
"""

import sqlite3
from dataclasses import dataclass, replace
from typing import Literal

from adapters.db import write
from adapters.saved_store import key_of, saved_by_key

PAGE_SIZE = 30
# The list shows one line of it.
SUMMARY_CHARS = 200


@dataclass(frozen=True)
class Item:
    id: int
    feed_id: int | None  # None: a saved item
    source: str  # the title of the feed, or its address; empty for a saved item
    url: str
    title: str
    summary: str
    time: int  # published_at, else when it was stored
    read: bool
    saved_id: int | None = None  # the saved item of this address
    direct: bool = False  # that item is not a copy of a post
    link: bool = False  # that item is a link: an address added by hand
    pending: bool = False  # a link whose page is still to be read
    memo: str = ""  # of a link
    remind_on: str | None = None  # YYYY-MM-DD, of a link
    remind_status: str | None = None  # waiting, sent, missed or read


# "links" holds the addresses the user added by hand, and nothing else holds them:
# "unread" and "all" are posts and post bookmarks, "saved" the bookmarks only.
View = Literal["unread", "all", "saved", "links"]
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
# A copy whose original is in the list. Takes the user id.
_DOUBLE = (
    "EXISTS (SELECT 1 FROM items AS source "
    "JOIN subscriptions ON subscriptions.feed_id = source.feed_id "
    "WHERE source.id = items.source_item_id AND subscriptions.user_id = ? "
    "AND (source.url <> '' OR source.title <> '' OR source.summary <> ''))"
)


def _scope(user_id: int, feed_id: int | None) -> tuple[str, list[int]]:
    if feed_id is None:
        return "subscriptions.user_id = ?", [user_id]
    return "subscriptions.user_id = ? AND subscriptions.feed_id = ?", [user_id, feed_id]


def _after(after: Cursor | None) -> tuple[list[str], list[int]]:
    if after is None:
        return [], []
    time, item_id = after
    # The first condition alone bounds the index range.
    return [f"{_TIME} <= ? AND ({_TIME} < ? OR items.id < ?)"], [time, time, item_id]


def _posts(
    con: sqlite3.Connection,
    user_id: int,
    unread_only: bool,
    feed_id: int | None,
    after: Cursor | None,
    limit: int,
) -> list[Item]:
    older, inner = _after(after)
    conditions = ["items.feed_id = subscriptions.feed_id", _SHOWN, *older]
    if unread_only:
        conditions.append(f"NOT {_READ}")
        inner.append(user_id)
    where, scope = _scope(user_id, feed_id)
    # Each feed gives at most the limit from its index, so the sort stays small.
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
    return [Item(*row[:7], read=bool(row[7])) for row in rows]


def _saved(
    con: sqlite3.Connection,
    user_id: int,
    view: View,
    after: Cursor | None,
    limit: int,
    unread_only: bool,
) -> list[Item]:
    older, values = _after(after)
    conditions = ["items.owner_id = ?", _SHOWN, *older]
    values = [user_id, *values]
    conditions.append(f"items.is_link = {int(view == 'links')}")
    if view in ("unread", "all"):
        conditions.append(f"NOT {_DOUBLE}")
        values.append(user_id)
    if unread_only or view == "unread":
        conditions.append(f"NOT {_READ}")
        values.append(user_id)
    rows = con.execute(
        "SELECT items.id, items.url, items.title, "  # noqa: S608
        f"substr(items.summary, 1, ?), {_TIME} AS time, {_READ}, "
        "items.source_item_id IS NULL, items.is_link, "
        "items.pending_notify IS NOT NULL, items.memo, reminders.on_date, "
        "reminders.status "
        "FROM items LEFT JOIN reminders ON reminders.item_id = items.id "
        f"WHERE {' AND '.join(conditions)} "
        f"ORDER BY {_TIME} DESC, items.id DESC LIMIT ?",
        (SUMMARY_CHARS, user_id, *values, limit),
    ).fetchall()
    return [
        Item(
            id=row[0],
            feed_id=None,
            source="",
            url=row[1],
            title=row[2],
            summary=row[3],
            time=row[4],
            read=bool(row[5]),
            saved_id=row[0],
            direct=bool(row[6]),
            link=bool(row[7]),
            pending=bool(row[8]),
            memo=row[9],
            remind_on=row[10],
            remind_status=row[11],
        )
        for row in rows
    ]


def _mark_saved(con: sqlite3.Connection, user_id: int, items: list[Item]) -> list[Item]:
    """Tell which posts of a page are saved."""
    keys = {
        item.id: key_of(item.url, item.id) for item in items if item.feed_id is not None
    }
    found = saved_by_key(con, user_id, list(keys.values())) if keys else {}
    return [
        replace(item, saved_id=saved.id, direct=saved.direct, link=saved.link)
        if item.id in keys and (saved := found.get(keys[item.id]))
        else item
        for item in items
    ]


def page(
    con: sqlite3.Connection,
    user_id: int,
    view: View,
    feed_id: int | None,
    after: Cursor | None,
    size: int = PAGE_SIZE,
    unread_only: bool = False,
) -> tuple[list[Item], Cursor | None]:
    """The newest items after the cursor, and the cursor of the next page.

    A chosen feed holds its posts only. "saved" and "links" take no feed.
    unread_only narrows "links"; the other views say it by their name.
    """
    # One more than a page tells whether another page follows.
    limit = size + 1
    rows: list[Item] = []
    own = view in ("saved", "links")
    if not own:
        rows = _posts(con, user_id, view == "unread", feed_id, after, limit)
    if own or feed_id is None:
        links_unread = view == "links" and unread_only
        rows += _saved(con, user_id, view, after, limit, links_unread)
    rows.sort(key=lambda item: (item.time, item.id), reverse=True)
    items = _mark_saved(con, user_id, rows[:size])
    more = len(rows) > size
    return items, (items[-1].time, items[-1].id) if more else None


def has_saved(con: sqlite3.Connection, user_id: int) -> bool:
    """Whether a post is bookmarked. Links do not count."""
    return (
        con.execute(
            "SELECT 1 FROM items WHERE owner_id = ? AND is_link = 0 LIMIT 1",
            (user_id,),
        ).fetchone()
        is not None
    )


def unread_count(
    con: sqlite3.Connection, user_id: int, view: View, feed_id: int | None
) -> int:
    if view == "links":
        (links,) = con.execute(
            "SELECT count(*) FROM items WHERE items.owner_id = ? "  # noqa: S608
            f"AND items.is_link = 1 AND {_SHOWN} AND NOT {_READ}",
            (user_id, user_id),
        ).fetchone()
        return links
    total = 0
    if view != "saved":
        where, scope = _scope(user_id, feed_id)
        (total,) = con.execute(
            "SELECT count(*) FROM subscriptions "  # noqa: S608
            "JOIN items ON items.feed_id = subscriptions.feed_id "
            f"WHERE {where} AND {_SHOWN} AND NOT {_READ}",
            (*scope, user_id),
        ).fetchone()
    if view == "saved" or feed_id is None:
        double = "" if view == "saved" else f" AND NOT {_DOUBLE}"
        values = [user_id] if view == "saved" else [user_id, user_id]
        (saved,) = con.execute(
            "SELECT count(*) FROM items WHERE items.owner_id = ? "  # noqa: S608
            f"AND items.is_link = 0 AND {_SHOWN}{double} AND NOT {_READ}",
            (*values, user_id),
        ).fetchone()
        total += saved
    return total


def set_read(
    con: sqlite3.Connection, user_id: int, item_id: int, read: bool, now: int
) -> bool:
    """Also for its original or copies. False if the item is not one of the user's."""
    with write(con):
        found = con.execute(
            "SELECT items.source_item_id FROM items "  # noqa: S608
            f"WHERE items.id = ? AND {_SHOWN} AND (items.owner_id = ? "
            "OR EXISTS (SELECT 1 FROM subscriptions "
            "WHERE subscriptions.feed_id = items.feed_id "
            "AND subscriptions.user_id = ?))",
            (item_id, user_id, user_id),
        ).fetchone()
        if found is None:
            return False
        linked = {item_id}
        source: int | None = found[0]
        if (
            source is not None
            and con.execute(
                "SELECT 1 FROM items JOIN subscriptions "
                "ON subscriptions.feed_id = items.feed_id "
                "WHERE items.id = ? AND subscriptions.user_id = ?",
                (source, user_id),
            ).fetchone()
        ):
            linked.add(source)
        linked.update(
            row[0]
            for row in con.execute(
                "SELECT id FROM items WHERE source_item_id = ? AND owner_id = ?",
                (item_id, user_id),
            )
        )
        if read:
            con.executemany(
                "INSERT INTO item_states (user_id, item_id, read_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id, item_id) "
                "DO UPDATE SET read_at = coalesce(read_at, excluded.read_at)",
                [(user_id, linked_id, now) for linked_id in linked],
            )
        else:
            con.executemany(
                "DELETE FROM item_states WHERE user_id = ? AND item_id = ?",
                [(user_id, linked_id) for linked_id in linked],
            )
    return True


def read_all(
    con: sqlite3.Connection,
    user_id: int,
    view: View,
    feed_id: int | None,
    before: int,
    now: int,
) -> None:
    """Mark what was stored up to `before` as read, in one statement.

    A post and its copy change together.
    """
    parts: list[str] = []
    values: list[int] = []
    if view == "links":
        # A link has no original, and no post is read along with it.
        parts.append(
            f"SELECT items.id FROM items WHERE items.owner_id = ? AND {_SHOWN} "  # noqa: S608
            "AND items.is_link = 1 AND items.created_at <= ?"
        )
        values += [user_id, before]
    elif view != "saved":
        where, scope = _scope(user_id, feed_id)
        posts = (
            "SELECT items.id FROM subscriptions "  # noqa: S608
            "JOIN items ON items.feed_id = subscriptions.feed_id "
            f"WHERE {where} AND {_SHOWN} AND items.created_at <= ?"
        )
        parts += [
            posts,
            "SELECT id FROM items WHERE owner_id = ? "  # noqa: S608
            f"AND source_item_id IN ({posts})",
        ]
        values += [*scope, before, user_id, *scope, before]
    if view != "links" and (view == "saved" or feed_id is None):
        parts += [
            f"SELECT items.id FROM items WHERE items.owner_id = ? AND {_SHOWN} "  # noqa: S608
            "AND items.is_link = 0 AND items.created_at <= ?",
            "SELECT source.id FROM items AS copy "
            "JOIN items AS source ON source.id = copy.source_item_id "
            "JOIN subscriptions ON subscriptions.feed_id = source.feed_id "
            "WHERE copy.owner_id = ? AND copy.created_at <= ? "
            "AND subscriptions.user_id = ?",
        ]
        values += [user_id, before, user_id, before, user_id]
    con.execute(
        "INSERT INTO item_states (user_id, item_id, read_at) "  # noqa: S608
        f"SELECT ?, id, ? FROM ({' UNION '.join(parts)}) WHERE true "
        "ON CONFLICT (user_id, item_id) "
        "DO UPDATE SET read_at = excluded.read_at WHERE read_at IS NULL",
        (user_id, now, *values),
    )
