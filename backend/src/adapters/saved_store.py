"""Saved URLs and saved copies of posts in SQLite. Callers pass the time."""

import sqlite3
from dataclasses import dataclass, replace

from adapters.db import write
from adapters.delivery_store import queue_saved
from adapters.feed_store import Refused
from adapters.http import parse_url
from core.items import MAX_TITLE
from core.saved import (
    MAX_SAVED,
    SAVE_WINDOW,
    SAVES_PER_HOUR,
    Link,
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
    con: sqlite3.Connection, user_id: int, address: str, now: int
) -> tuple[int, str, str, str, int, bool] | None:
    """Turn the post bookmark of an address into a link added now. Nothing is sent.

    It no longer follows its post, and is unread and on top, as what was just added.
    Returns its id, url, title, summary, time and that it is unread, or None if the
    address has no bookmark.
    """
    key = saved_key(address)
    with write(con):
        found = saved_by_key(con, user_id, [key]).get(key)
        if found is None or found.link:
            return None
        url, title, summary = con.execute(
            "UPDATE items SET is_link = 1, source_item_id = NULL, created_at = ?, "
            "published_at = NULL WHERE id = ? RETURNING url, title, summary",
            (now, found.id),
        ).fetchall()[0]
        con.execute(
            "DELETE FROM item_states WHERE user_id = ? AND item_id = ?",
            (user_id, found.id),
        )
    return found.id, url, title, summary, now, False


def reserve(con: sqlite3.Connection, user_id: int, address: str, now: int) -> None:
    """Count one direct save, refused or not later on."""
    with write(con):
        _check_new(con, user_id, saved_key(address))
        _count_save(con, user_id, now)


def reserve_silently(con: sqlite3.Connection, user_id: int, now: int) -> None:
    """reserve() for a caller that must not learn what is saved (issue #96).

    Called before the address is looked up: every attempt is counted, and the limits
    refuse saved, bookmarked and new addresses alike. add_url() still refuses a saved
    one.
    """
    with write(con):
        _check_limit(con, user_id)
        _count_save(con, user_id, now)


def _count_save(con: sqlite3.Connection, user_id: int, now: int) -> None:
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
    now: int,
    notify: bool = True,
) -> int:
    """Store a direct save under its address, for the job to read its page."""
    key = saved_key(address)
    with write(con):
        _check_new(con, user_id, key)
        ((item_id,),) = con.execute(
            "INSERT INTO items "
            "(owner_id, dedupe_key, url, title, created_at, is_link, pending_notify) "
            "VALUES (?, ?, ?, ?, ?, 1, ?) RETURNING id",
            (user_id, key, address, address[:MAX_TITLE], now, notify),
        ).fetchall()
    return item_id


@dataclass(frozen=True)
class Pending:
    """A saved link whose page is still to be read."""

    item_id: int
    url: str


def abandoned_links(con: sqlite3.Connection) -> list[int]:
    """Links that a run claimed and did not finish. Only one job runs at a time."""
    rows = con.execute(
        "SELECT id FROM items WHERE pending_notify IS NOT NULL AND pending_tries > 0"
    ).fetchall()
    return [row[0] for row in rows]


def waiting_links(con: sqlite3.Connection, limit: int) -> list[int]:
    """The links to read next. The users take turns, each with the oldest first."""
    rows = con.execute(
        "SELECT id FROM (SELECT id, "
        "row_number() OVER (PARTITION BY owner_id ORDER BY id) AS turn "
        "FROM items WHERE pending_notify IS NOT NULL AND pending_tries = 0) "
        "ORDER BY turn, id LIMIT ?",
        (limit,),
    ).fetchall()
    return [row[0] for row in rows]


def claim_link(con: sqlite3.Connection, item_id: int) -> Pending | None:
    """Count the one attempt before it is made. None if the link is gone."""
    row = con.execute(
        "UPDATE items SET pending_tries = 1 "
        "WHERE id = ? AND pending_notify IS NOT NULL RETURNING id, url",
        (item_id,),
    ).fetchall()
    return Pending(*row[0]) if row else None


def finish_link(
    con: sqlite3.Connection, item_id: int, link: Link | None, now: int
) -> None:
    """Store what was read, None for nothing, and queue the delivery, if wanted.

    One transaction. A link that was deleted meanwhile is left alone.
    """
    with write(con):
        row = con.execute(
            "SELECT owner_id, url, pending_notify FROM items "
            "WHERE id = ? AND pending_notify IS NOT NULL",
            (item_id,),
        ).fetchone()
        if row is None:
            return
        user_id, url, notify = row
        if link is not None:
            if link.address != url:
                key = saved_key(link.address)
                other = saved_by_key(con, user_id, [key]).get(key)
                # The key stays that of what was typed, so that saving the short
                # link again is refused. A link already saved under what it leads
                # to: both rows stay, each under its own address.
                if other is not None and other.id != item_id and not other.link:
                    # A post bookmark of it: this link takes its place, with what
                    # it held, and as with adopt() nothing is sent.
                    ((title, summary),) = con.execute(
                        "DELETE FROM items WHERE id = ? RETURNING title, summary",
                        (other.id,),
                    ).fetchall()
                    link = replace(
                        link,
                        title=link.title or title,
                        summary=link.summary or summary,
                    )
                    notify = False
                    other = None
                if other is None or other.id == item_id:
                    url = link.address
                    con.execute("UPDATE items SET url = ? WHERE id = ?", (url, item_id))
            con.execute(
                "UPDATE items SET title = ?, summary = ? WHERE id = ?",
                (link.title or url[:MAX_TITLE], link.summary, item_id),
            )
        con.execute(
            "UPDATE items SET pending_notify = NULL, pending_tries = 0 WHERE id = ?",
            (item_id,),
        )
        if notify:
            queue_saved(con, user_id, item_id, now)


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
