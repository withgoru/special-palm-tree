"""/api/items: the posts of the signed-in user's feeds, their saved URLs and states."""

import re
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, replace
from functools import partial
from sqlite3 import Connection
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StrictBool

from adapters.db import connect
from adapters.feed_store import Refused, subscription
from adapters.http import names_private_address, parse_url
from adapters.item_store import (
    SUMMARY_CHARS,
    Cursor,
    Item,
    View,
    has_saved,
    page,
    read_all,
    set_read,
    unread_count,
)
from adapters.reminder_store import PastDate, Preferences, preferences, save_note
from adapters.saved_store import (
    add_url,
    adopt,
    delete_saved,
    reserve,
    reserve_silently,
    save_post,
    unsave_post,
)
from api.deps import ApiError, Context, Ctx, CurrentUser, Db
from core.feed import FeedError
from core.items import MAX_TITLE, MAX_URL
from core.reminder import (
    DEFAULT_ZONE,
    MAX_MEMO,
    is_time_zone,
    parse_date,
    time_text,
    today,
)
from core.saved import saved_address

router = APIRouter(prefix="/api/items")

# Larger numbers do not fit in SQLite.
_MAX = 2**63 - 1
Id = Annotated[int, Field(ge=1, le=_MAX)]
ItemId = Annotated[int, Path(ge=1, le=_MAX)]
_STATUS = {
    "already_saved": 409,
    "save_limit": 409,
    "saved_directly": 409,
    "rate_limited": 429,
}


class ReadState(BaseModel):
    read: StrictBool


class ReadAll(BaseModel):
    filter: View
    feed_id: Id | None = None
    before: Annotated[int, Field(ge=0, le=_MAX)]


class NewSave(BaseModel):
    url: Annotated[str, Field(min_length=1, max_length=MAX_URL)]
    # False: nothing is sent to Discord (a link put into the Reader).
    notify: StrictBool = True


class Note(BaseModel):
    # Room for spaces that are collapsed away.
    memo: Annotated[str, Field(max_length=4 * MAX_MEMO)]
    remind_on: Annotated[str, Field(max_length=10)] | None
    # The browser's zone, for a user who has none yet.
    time_zone: Annotated[str, Field(max_length=64)] | None = None


def _remind(settings: Preferences) -> dict[str, Any]:
    """What the link screen needs to speak of reminders."""
    return {
        "time": time_text(settings.minute),
        "time_zone": settings.time_zone,
        "connected": settings.connected,
        "waiting": settings.waiting,
    }


def _status(status: str | None, remind_on: str | None, day: str) -> str | None:
    """A day that is over shows as missed before the job has run."""
    if status == "waiting" and remind_on is not None and remind_on < day:
        return "missed"
    return status


def _refused(error: Refused) -> ApiError:
    code = str(error)
    return ApiError(_STATUS[code], code, error.details)


def _with_db[T](ctx: Context, work: Callable[[Connection], T]) -> T:
    # A connection per step: none stays open while a page is fetched.
    with closing(connect(ctx.settings.database_path)) as con:
        return work(con)


def _cursor(value: str) -> Cursor:
    match = re.fullmatch(r"([0-9]{1,19})\.([0-9]{1,19})", value)
    if match is None or max(int(match[1]), int(match[2])) > _MAX:
        raise ApiError(400, "invalid_request")
    return int(match[1]), int(match[2])


def _check_feed(con: Connection, user_id: int, feed_id: int | None) -> None:
    if feed_id is not None and subscription(con, user_id, feed_id) is None:
        raise ApiError(404, "not_found")


@router.get("")
def list_items(
    user: CurrentUser,
    ctx: Ctx,
    con: Db,
    filter_: Annotated[View, Query(alias="filter")] = "unread",
    feed_id: Annotated[int | None, Query(ge=1, le=_MAX)] = None,
    cursor: Annotated[str | None, Query(max_length=40)] = None,
    unread: bool = False,  # of "links" only
) -> dict[str, Any]:
    after = None if cursor is None else _cursor(cursor)
    # Taken before the reading: "read all" must not cover what was stored after it.
    time = ctx.now()
    # Saved items and links belong to no feed.
    if filter_ in ("saved", "links"):
        feed_id = None
    _check_feed(con, user.id, feed_id)
    items, more = page(con, user.id, filter_, feed_id, after, unread_only=unread)
    remind: dict[str, Any] = {}
    if filter_ == "links":
        settings = preferences(con, user.id)
        remind = {"remind": _remind(settings)}
        day = today(time, settings.time_zone or DEFAULT_ZONE)
        items = [
            replace(
                item,
                remind_status=_status(item.remind_status, item.remind_on, day),
            )
            for item in items
        ]
    return {
        **remind,
        "items": [asdict(item) for item in items],
        "next_cursor": None if more is None else f"{more[0]}.{more[1]}",
        "time": time,
        # Counted for the first page only.
        "unread": None if after else unread_count(con, user.id, filter_, feed_id),
        "has_saved": has_saved(con, user.id),
    }


def _link(
    item_id: int,
    url: str,
    title: str,
    summary: str,
    time: int,
    read: bool,
    pending: bool = False,
) -> dict[str, Any]:
    """A stored link as the list shows it."""
    shown = summary[:SUMMARY_CHARS]
    item = Item(item_id, None, "", url, title, shown, time, read, item_id, True, True)
    return asdict(replace(item, pending=pending))


async def store_link(
    ctx: Context,
    user_id: int,
    url: str,
    *,
    notify: bool,
    silent: bool = False,
) -> dict[str, Any]:
    """Store an address. No page is fetched: the job reads it. It is never logged.

    silent: for a caller that must not learn what is saved (api/shortcut.py). The
    limits are then checked and counted before anything is looked up.
    Raises Refused for the caller to answer.
    """
    parse = partial(parse_url, service_domain=ctx.settings.service_domain)
    try:
        address = saved_address(url, parse)
    except FeedError as error:
        raise ApiError(400, error.code) from None
    now = ctx.now()
    if silent:
        await run_in_threadpool(
            _with_db, ctx, lambda con: reserve_silently(con, user_id, now)
        )
    # A bookmarked post becomes a link: nothing is fetched or counted.
    if bookmark := await run_in_threadpool(
        _with_db, ctx, lambda con: adopt(con, user_id, address, now)
    ):
        return _link(*bookmark)
    if not silent:
        await run_in_threadpool(
            _with_db, ctx, lambda con: reserve(con, user_id, address, now)
        )
    # A name that leads to a private address is refused while the user can be told.
    if await names_private_address(parse(address, None), ctx.resolve):
        raise ApiError(400, "blocked_url")
    item_id = await run_in_threadpool(
        _with_db, ctx, lambda con: add_url(con, user_id, address, now, notify)
    )
    title = address[:MAX_TITLE]
    return _link(item_id, address, title, "", now, False, pending=True)


@router.post("", status_code=201)
async def save_url(body: NewSave, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        return await store_link(ctx, user.id, body.url, notify=body.notify)
    except Refused as error:
        raise _refused(error) from None


@router.post("/{item_id}/save")
def save_item(item_id: ItemId, user: CurrentUser, ctx: Ctx, con: Db) -> dict[str, Any]:
    try:
        saved = save_post(con, user.id, item_id, ctx.now())
    except Refused as error:
        raise _refused(error) from None
    if saved is None:
        raise ApiError(404, "not_found")
    return {"saved_id": saved.id, "direct": saved.direct}


@router.delete("/{item_id}/save")
def unsave_item(item_id: ItemId, user: CurrentUser, con: Db) -> dict[str, str]:
    try:
        found = unsave_post(con, user.id, item_id)
    except Refused as error:
        raise _refused(error) from None
    if not found:
        raise ApiError(404, "not_found")
    return {"status": "ok"}


@router.delete("/{item_id}")
def delete_item(item_id: ItemId, user: CurrentUser, con: Db) -> dict[str, str]:
    if not delete_saved(con, user.id, item_id):
        raise ApiError(404, "not_found")
    return {"status": "ok"}


@router.post("/read-all")
def mark_all_read(
    body: ReadAll, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, str]:
    feed_id = None if body.filter in ("saved", "links") else body.feed_id
    _check_feed(con, user.id, feed_id)
    now = ctx.now()
    read_all(con, user.id, body.filter, feed_id, min(body.before, now), now)
    return {"status": "ok"}


@router.patch("/{item_id}")
def change_item(
    item_id: ItemId, body: ReadState, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, str]:
    if not set_read(con, user.id, item_id, body.read, ctx.now()):
        raise ApiError(404, "not_found")
    return {"status": "ok"}


@router.patch("/{item_id}/note")
def change_note(
    item_id: ItemId, body: Note, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, Any]:
    """The memo and the reminder date of a link."""
    memo = " ".join(body.memo.split())
    if len(memo) > MAX_MEMO:
        raise ApiError(400, "invalid_request")
    if body.remind_on is not None and parse_date(body.remind_on) is None:
        raise ApiError(400, "invalid_request")
    zone = body.time_zone
    if zone is not None and not is_time_zone(zone):
        # A browser may name a zone the server does not know.
        zone = None
    now = ctx.now()
    try:
        note = save_note(con, user.id, item_id, memo, body.remind_on, zone, now)
    except PastDate:
        raise ApiError(400, "past_date") from None
    if note is None:
        raise ApiError(404, "not_found")
    settings = preferences(con, user.id)
    day = today(now, settings.time_zone or DEFAULT_ZONE)
    return {
        "memo": note.memo,
        "remind_on": note.remind_on,
        "remind_status": _status(note.status, note.remind_on, day),
        "read": note.read,
        "remind": _remind(settings),
    }
