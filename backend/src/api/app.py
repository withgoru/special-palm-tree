"""FastAPI application."""

import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextlib import closing
from functools import partial

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse

from adapters.config import Settings, load_settings
from adapters.db import connect
from adapters.feed_store import last_backed_up, last_collected
from adapters.http import Resolve, fetch_page, resolve_host
from adapters.services import Post, post
from api import auth, feeds, invites, items, me, reader, shortcut
from api.deps import ApiError, Context, Ctx
from core.fetch import LinkFetch
from core.origin import is_own_origin

router = APIRouter(prefix="/api")
health_router = APIRouter()


@router.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "ok"}


# No sign-in: the consent question is asked on the login screen too. Public values only.
@router.get("/config")
def config(ctx: Ctx) -> dict[str, str | None]:
    return {"gtm_id": ctx.settings.gtm_id or None}


# Collection runs every minute; the monitor hears of it after an hour without one.
STALE_AFTER = 3600
# Backups run daily, so this is one missed run.
BACKUP_STALE_AFTER = 36 * 3600


def _freshness(
    ctx: Context, read: Callable[[sqlite3.Connection], int | None], limit: int
) -> PlainTextResponse:
    try:
        with closing(connect(ctx.settings.database_path)) as con:
            at = read(con)
    except sqlite3.Error, ValueError:
        at = None
    if at is None or ctx.now() - at > limit:
        return PlainTextResponse("stale", status_code=503)
    return PlainTextResponse("ok")


# Separate from /health so that the two alerts differ.
@router.api_route("/health/backup", methods=["GET", "HEAD"])
def backup_health(ctx: Ctx) -> PlainTextResponse:
    return _freshness(ctx, last_backed_up, BACKUP_STALE_AFTER)


# Outside /api, so Caddy names the path (deploy/Caddyfile). Some monitors send HEAD.
@health_router.api_route("/health", methods=["GET", "HEAD"])
def health(ctx: Ctx) -> PlainTextResponse:
    return _freshness(ctx, last_collected, STALE_AFTER)


def _error(
    status: int, code: str, details: dict[str, int | str] | None = None
) -> JSONResponse:
    return JSONResponse({"error": code, **(details or {})}, status_code=status)


def _clock() -> int:
    return int(time.time())


def create_app(
    settings: Settings,
    send: Post = post,
    now: Callable[[], int] = _clock,
    fetch: LinkFetch | None = None,
    resolve: Resolve = resolve_host,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    fetch = fetch or partial(fetch_page, service_domain=settings.service_domain)
    app.state.context = Context(settings, send, now, fetch, resolve)

    @app.middleware("http")
    async def check_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # The save-key route takes no cookie, so it needs no Origin (api/shortcut.py).
        # The path as routed, not as rebuilt from the Host header.
        exempt = request.method == "POST" and request.scope["path"] == shortcut.PATH
        if (
            request.method not in ("GET", "HEAD", "OPTIONS")
            and not exempt
            and not is_own_origin(
                request.headers.get("origin"), settings.service_domain
            )
        ):
            return _error(403, "forbidden_origin")
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError) -> JSONResponse:
        return _error(error.status, error.code, error.details)

    # The default response repeats the input, which holds addresses and codes.
    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error(400, "invalid_request")

    app.include_router(router)
    app.include_router(health_router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(feeds.router)
    app.include_router(invites.router)
    app.include_router(items.router)
    app.include_router(reader.router)
    app.include_router(shortcut.router)
    return app


app = create_app(load_settings())
