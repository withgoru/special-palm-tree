"""/api/items: the posts of the signed-in user's feeds and their read states."""

import re
from dataclasses import asdict
from sqlite3 import Connection
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query
from pydantic import BaseModel, Field, StrictBool

from adapters.feed_store import subscription
from adapters.item_store import Cursor, page, read_all, set_read, unread_count
from api.deps import ApiError, Ctx, CurrentUser, Db

router = APIRouter(prefix="/api/items")

# Larger numbers do not fit in SQLite.
_MAX = 2**63 - 1
Id = Annotated[int, Field(ge=1, le=_MAX)]
ItemId = Annotated[int, Path(ge=1, le=_MAX)]
# "saved" comes with saving (docs/design.md section 5).
Filter = Literal["unread", "all"]


class ReadState(BaseModel):
    read: StrictBool


class ReadAll(BaseModel):
    filter: Filter
    feed_id: Id | None = None
    before: Annotated[int, Field(ge=0, le=_MAX)]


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
    filter_: Annotated[Filter, Query(alias="filter")] = "unread",
    feed_id: Annotated[int | None, Query(ge=1, le=_MAX)] = None,
    cursor: Annotated[str | None, Query(max_length=40)] = None,
) -> dict[str, Any]:
    after = None if cursor is None else _cursor(cursor)
    # Taken before the reading: "read all" must not cover what was stored after it.
    time = ctx.now()
    _check_feed(con, user.id, feed_id)
    items, more = page(con, user.id, filter_ == "unread", feed_id, after)
    return {
        "items": [asdict(item) for item in items],
        "next_cursor": None if more is None else f"{more[0]}.{more[1]}",
        "time": time,
        # Counted for the first page only.
        "unread": None if after else unread_count(con, user.id, feed_id),
    }


@router.post("/read-all")
def mark_all_read(
    body: ReadAll, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, str]:
    _check_feed(con, user.id, body.feed_id)
    # Without saved items, "unread" and "all" cover the same posts.
    now = ctx.now()
    read_all(con, user.id, body.feed_id, min(body.before, now), now)
    return {"status": "ok"}


@router.patch("/{item_id}")
def change_item(
    item_id: ItemId, body: ReadState, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, str]:
    if not set_read(con, user.id, item_id, body.read, ctx.now()):
        raise ApiError(404, "not_found")
    return {"status": "ok"}
