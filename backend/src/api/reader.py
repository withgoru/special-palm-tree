"""/api/items/{id}/page: the page of one of the user's items, passed on as it came.

For the reader (issue #61): a browser may not read other sites itself. Nothing is
stored or parsed here, and neither the address nor the page is logged.
"""

from contextlib import closing

from fastapi import APIRouter, Response
from fastapi.concurrency import run_in_threadpool

from adapters.db import connect
from adapters.feed_store import Refused
from adapters.http import error_code
from adapters.reader_store import reserve
from api.deps import ApiError, Context, Ctx, CurrentUser
from api.items import ItemId
from core.reader import READS_AT_ONCE, is_html, relay_type

router = APIRouter(prefix="/api/items")


def _reserve(ctx: Context, user_id: int, item_id: int) -> str | None:
    # Closed before the fetch.
    with closing(connect(ctx.settings.database_path)) as con:
        return reserve(con, user_id, item_id, ctx.now())


# POST and the Origin check (api/app.py) keep other sites from opening it. The two
# headers keep a browser from showing the page as a document of this origin.
@router.post("/{item_id}/page")
async def item_page(item_id: ItemId, user: CurrentUser, ctx: Ctx) -> Response:
    # No await between the test and the addition.
    if user.id in ctx.reading or len(ctx.reading) >= READS_AT_ONCE:
        raise ApiError(429, "reader_busy")
    ctx.reading.add(user.id)
    try:
        url = await run_in_threadpool(_reserve, ctx, user.id, item_id)
        if url is None:
            raise ApiError(404, "not_found")
        try:
            page = await ctx.fetch(url)
        except Exception as error:
            # The message of the error could quote the address: only its code is used.
            code = error_code(error)
            raise ApiError(400 if code == "blocked_url" else 422, code) from None
    except Refused as error:
        raise ApiError(429, str(error)) from None
    finally:
        ctx.reading.discard(user.id)
    if not is_html(page.content_type, page.body):
        raise ApiError(422, "not_html")
    return Response(
        page.body,
        headers={
            "Content-Type": relay_type(page.content_type),
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
        },
    )
