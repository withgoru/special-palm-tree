"""/api/feeds: the signed-in user's subscriptions."""

import logging
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from functools import partial
from sqlite3 import Connection
from typing import Annotated, Any

from fastapi import APIRouter, Path
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StrictBool

from adapters.db import connect
from adapters.feed_store import (
    Refused,
    add,
    feed_exists,
    reserve,
    resume,
    set_notify,
    subscriptions,
    unsubscribe,
)
from adapters.http import error_code, parse_url
from api.deps import ApiError, Context, Ctx, CurrentUser, Db
from core.feed import FeedError
from core.items import MAX_URL
from core.subscribe import find_feed, normalize_url

router = APIRouter(prefix="/api/feeds")
log = logging.getLogger(__name__)

# Larger numbers do not fit in SQLite.
FeedId = Annotated[int, Path(ge=1, le=2**63 - 1)]

_STATUS = {
    "already_subscribed": 409,
    "feed_limit_user": 409,
    "feed_limit_total": 409,
    "rate_limited": 429,
    "not_stopped": 409,
    "resume_limited": 429,
}


class NewFeed(BaseModel):
    url: Annotated[str, Field(min_length=1, max_length=MAX_URL)]


class Notify(BaseModel):
    notify: StrictBool


def _refused(error: Refused) -> ApiError:
    code = str(error)
    return ApiError(_STATUS[code], code)


def _with_db[T](ctx: Context, work: Callable[[Connection], T]) -> T:
    # A connection per step: none stays open while a feed is fetched.
    with closing(connect(ctx.settings.database_path)) as con:
        return work(con)


@router.get("")
def list_feeds(user: CurrentUser, con: Db) -> dict[str, list[dict[str, Any]]]:
    return {"feeds": [asdict(feed) for feed in subscriptions(con, user.id)]}


@router.post("", status_code=201)
async def add_feed(body: NewFeed, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    parse = partial(parse_url, service_domain=ctx.settings.service_domain)

    def known(url: str) -> bool:
        return _with_db(ctx, lambda con: feed_exists(con, url))

    try:
        url = normalize_url(body.url, parse)
    except FeedError as error:
        raise ApiError(400, error.code) from error
    try:
        added = await run_in_threadpool(
            _with_db, ctx, lambda con: reserve(con, user.id, url, ctx.now())
        )
        if added is None:
            try:
                found = await find_feed(url, ctx.fetch, parse, known)
            except Exception as error:
                code = error_code(error)
                if code == "failed":
                    log.error("feed add error=%s", type(error).__name__)
                raise ApiError(422, code) from error
            added = await run_in_threadpool(
                _with_db,
                ctx,
                lambda con: add(con, user.id, found.url, found.title, ctx.now()),
            )
    except Refused as error:
        raise _refused(error) from error
    return asdict(added)


@router.patch("/{feed_id}")
def patch_feed(
    feed_id: FeedId, body: Notify, user: CurrentUser, con: Db
) -> dict[str, Any]:
    feed = set_notify(con, user.id, feed_id, body.notify)
    if feed is None:
        raise ApiError(404, "not_found")
    return asdict(feed)


@router.delete("/{feed_id}")
def delete_feed(feed_id: FeedId, user: CurrentUser, con: Db) -> dict[str, str]:
    if not unsubscribe(con, user.id, feed_id):
        raise ApiError(404, "not_found")
    return {"status": "ok"}


@router.post("/{feed_id}/resume")
def resume_feed(
    feed_id: FeedId, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, Any]:
    try:
        feed = resume(con, user.id, feed_id, ctx.now())
    except Refused as error:
        raise _refused(error) from error
    if feed is None:
        raise ApiError(404, "not_found")
    return asdict(feed)
