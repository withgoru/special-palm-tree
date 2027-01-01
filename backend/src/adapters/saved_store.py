"""Saved URLs and saved copies of posts in SQLite. Callers pass the time."""

import sqlite3
from dataclasses import dataclass

from adapters.db import write
from adapters.delivery_store import queue_saved
from adapters.feed_store import Refused
from adapters.http import parse_url
from core.saved import (
    MAX_SAVED,
    SAVE_WINDOW,
    SAVES_PER_HOUR,
    canonical_address,
    saved_key,
    with_fragment,
)

RATE_KIND = "url_save"


@dataclass(frozen=True)
class Saved:
    id: int
    direct: bool  # not a copy of a post: removing it needs a confirmation
    link: bool = False  # an address added by hand


def key_of(url: str, item_id: int) -> str:
    """The key under which a post is saved. Equal for equal addresses."""
    if not url:
        return saved_key(f"item:{item_id}")
    try:
        url = canonical_address(with_fragment(parse_url(url, None).href, url))
    except ValueError:
        pass
    return saved_key(url)


def saved_by_key(
    con: sqlite3.Connection, user_id: int, keys: list[str]
) -> dict[str, Saved]:
    # A row stored before canonical_address, or a copy of a post, can have the key
    # of another form of its address. A user has at most MAX_SAVED rows.
    rows = con.execute(
        "SELECT dedupe_key, id, source_item_id IS NULL, CASE "
        "WHEN url LIKE '%?%' OR url LIKE '%naver.com%' THEN url ELSE '' END, is_link "
        "FROM items WHERE owner_id = ? AND feed_id IS NULL",
        (user_id,),
    ).fetchall()
    found = {row[0]: Saved(row[1], bool(row[2]), bool(row[4])) for row in rows}
    for _, item_id, direct, url, link in rows:
        if url:
            saved = Saved(item_id, bool(direct), bool(link))
            found.setdefault(key_of(url, item_id), saved)
    return {key: found[key] for key in keys if key in found}


def _check_limit(con: sqlite3.Connection, user_id: int) -> None:
    (count,) = con.execute(
        "SELECT count(*) FROM items WHERE owner_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_SAVED:
        raise Refused("save_limit")


def _check_new(con: sqlite3.Connection, user_id: int, key: str) -> None:
    if found := saved_by_key(con, user_id, [key]).get(key):
        # The stored address: a copy of a post keeps that of the post.
        (url,) = con.execute(
            "SELECT url FROM items WHERE id = ?", (found.id,)
        ).fetchone()
        raise Refused("already_saved", {"id": found.id, "url": url})
    _check_limit(con, user_id)


def adopt(
    con: sqlite3.Connection, user_id: int, address: str
) -> tuple[int, str, str, str, int, bool] | None:
    """Turn the post bookmark of an address into a link. Nothing is sent.

    It no longer follows its post. Returns its id, url, title, summary, time and
    whether it is read, or None if the address has no bookmark.
    """
    key = saved_key(address)
    with write(con):
        found = saved_by_key(con, user_id, [key]).get(key)
        if found is None or found.link:
            return None
        con.execute(
            "UPDATE items SET is_link = 1, source_item_id = NULL WHERE id = ?",
            (found.id,),
        )
        row = con.execute(
            "SELECT id, url, title, summary, coalesce(published_at, created_at), "
            "EXISTS (SELECT 1 FROM item_states WHERE user_id = ? "
            "AND item_id = items.id AND read_at IS NOT NULL) "
            "FROM items WHERE id = ?",
            (user_id, found.id),
        ).fetchone()
    return (*row[:5], bool(row[5]))


def reserve(con: sqlite3.Connection, user_id: int, address: str, now: int) -> None:
    """Count one direct save before its page is fetched."""
    with write(con):
        _check_new(con, user_id, saved_key(address))
        (recent,) = con.execute(
            "SELECT count(*) FROM rate_events "
            "WHERE user_id = ? AND kind = ? AND created_at > ?",
            (user_id, RATE_KIND, now - SAVE_WINDOW),
        ).fetchone()
        if recent >= SAVES_PER_HOUR:
            raise Refused("rate_limited")
        con.execute(
            "INSERT INTO rate_events (user_id, kind, created_at) VALUES (?, ?, ?)",
            (user_id, RATE_KIND, now),
        )


def add_url(
    con: sqlite3.Connection,
    user_id: int,
    address: str,
    title: str,
    now: int,
    notify: bool = True,
    summary: str = "",
) -> int:
    """Store a direct save, with its delivery, if wanted, in the same transaction."""
    key = saved_key(address)
    with write(con):
        _check_new(con, user_id, key)
        ((item_id,),) = con.execute(
            "INSERT INTO items (owner_id, dedupe_key, url, title, summary, "
            "created_at, is_link) VALUES (?, ?, ?, ?, ?, ?, 1) RETURNING id",
            (user_id, key, address, title, summary, now),
        ).fetchall()
        if notify:
            queue_saved(con, user_id, item_id, now)
    return item_id


def _post(
    con: sqlite3.Connection, user_id: int, item_id: int
) -> tuple[str, str, str] | None:
    """url, title and summary of a post in the user's feeds."""
    return con.execute(
        "SELECT items.url, items.title, items.summary FROM items "
        "JOIN subscriptions ON subscriptions.feed_id = items.feed_id "
        "WHERE items.id = ? AND subscriptions.user_id = ? "
        "AND (items.url <> '' OR items.title <> '' OR items.summary <> '')",
        (item_id, user_id),
    ).fetchone()


def save_post(
    con: sqlite3.Connection, user_id: int, item_id: int, now: int
) -> Saved | None:
    """Copy a post, with its read state. Nothing is fetched or sent.

    None if the post is not one of the user's. A saved address stays as it is.
    """
    with write(con):
        post = _post(con, user_id, item_id)
        if post is None:
            return None
        key = key_of(post[0], item_id)
        if found := saved_by_key(con, user_id, [key]):
            return found[key]
        _check_limit(con, user_id)
        ((copy,),) = con.execute(
            "INSERT INTO items (owner_id, dedupe_key, url, title, summary, "
            "created_at, source_item_id) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
            (user_id, key, *post, now, item_id),
        ).fetchall()
        con.execute(
            "INSERT INTO item_states (user_id, item_id, read_at) "
            "SELECT user_id, ?, read_at FROM item_states "
            "WHERE user_id = ? AND item_id = ?",
            (copy, user_id, item_id),
        )
    return Saved(copy, direct=False)


def unsave_post(con: sqlite3.Connection, user_id: int, item_id: int) -> bool:
    """Remove the copy of a post. A direct save of its address is refused."""
    with write(con):
        post = _post(con, user_id, item_id)
        if post is None:
            return False
        key = key_of(post[0], item_id)
        found = saved_by_key(con, user_id, [key]).get(key)
        if found is not None:
            if found.direct:
                raise Refused("saved_directly")
            con.execute("DELETE FROM items WHERE id = ?", (found.id,))
    return True


def delete_saved(con: sqlite3.Connection, user_id: int, item_id: int) -> bool:
    """Its read state and delivery go with it (ON DELETE CASCADE)."""
    deleted = con.execute(
        "DELETE FROM items WHERE id = ? AND owner_id = ?", (item_id, user_id)
    )
    return deleted.rowcount == 1
