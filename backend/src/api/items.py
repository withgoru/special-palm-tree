"""/api/items: the posts of the signed-in user's feeds, their saved URLs and states."""

import re
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from functools import partial
from sqlite3 import Connection
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StrictBool

from adapters.db import connect
from adapters.feed_store import Refused, subscription
from adapters.http import parse_url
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
from adapters.saved_store import (
    add_url,
    adopt,
    delete_saved,
    reserve,
    save_post,
    unsave_post,
)
from api.deps import ApiError, Context, Ctx, CurrentUser, Db
from core.feed import FeedError
from core.items import MAX_TITLE, MAX_URL
from core.saved import find_link, saved_address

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
    return {
        "items": [asdict(item) for item in items],
        "next_cursor": None if more is None else f"{more[0]}.{more[1]}",
        "time": time,
        # Counted for the first page only.
        "unread": None if after else unread_count(con, user.id, filter_, feed_id),
        "has_saved": has_saved(con, user.id),
    }


def _link(
    item_id: int, url: str, title: str, summary: str, time: int, read: bool
) -> dict[str, Any]:
    """A stored link as the list shows it."""
    shown = summary[:SUMMARY_CHARS]
    item = Item(item_id, None, "", url, title, shown, time, read, item_id, True, True)
    return asdict(item)


@router.post("", status_code=201)
async def save_url(body: NewSave, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    """Store an address with what its page says of it. It is never logged."""
    parse = partial(parse_url, service_domain=ctx.settings.service_domain)
    try:
        address = saved_address(body.url, parse)
    except FeedError as error:
        raise ApiError(400, error.code) from None
    # No await between the test and the addition.
    if user.id in ctx.saving:
        raise ApiError(429, "save_busy")
    ctx.saving.add(user.id)
    try:
        # A bookmarked post becomes a link: nothing is fetched or counted.
        if bookmark := await run_in_threadpool(
            _with_db, ctx, lambda con: adopt(con, user.id, address)
        ):
            return _link(*bookmark)
        await run_in_threadpool(
            _with_db, ctx, lambda con: reserve(con, user.id, address, ctx.now())
        )
        try:
            link = await find_link(address, ctx.fetch)
        except FeedError as error:
            raise ApiError(400, error.code) from None
        # A Naver short link is stored as the post that it leads to.
        address, summary = link.address, link.summary
        title = link.title or address[:MAX_TITLE]
        # A short link may lead to a bookmarked post.
        if bookmark := await run_in_threadpool(
            _with_db, ctx, lambda con: adopt(con, user.id, address)
        ):
            return _link(*bookmark)
        now = ctx.now()
        item_id = await run_in_threadpool(
            _with_db,
            ctx,
            lambda con: add_url(
                con, user.id, address, title, now, body.notify, summary
            ),
        )
    except Refused as error:
        raise _refused(error) from None
    finally:
        ctx.saving.discard(user.id)
    return _link(item_id, address, title, summary, now, False)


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
