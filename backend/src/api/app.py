"""FastAPI application."""

import time
from collections.abc import Awaitable, Callable
from functools import partial

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from adapters.config import Settings, load_settings
from adapters.http import fetch_page
from adapters.services import Post, post
from api import auth, feeds, items, me
from api.deps import ApiError, Context
from core.fetch import Fetch
from core.origin import is_own_origin

router = APIRouter(prefix="/api")


@router.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "ok"}


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def _clock() -> int:
    return int(time.time())


def create_app(
    settings: Settings,
    send: Post = post,
    now: Callable[[], int] = _clock,
    fetch: Fetch | None = None,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    fetch = fetch or partial(fetch_page, service_domain=settings.service_domain)
    app.state.context = Context(settings, send, now, fetch)

    @app.middleware("http")
    async def check_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in ("GET", "HEAD", "OPTIONS") and not is_own_origin(
            request.headers.get("origin"), settings.service_domain
        ):
            return _error(403, "forbidden_origin")
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError) -> JSONResponse:
        return _error(error.status, error.code)

    # The default response repeats the input, which holds addresses and codes.
    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error(400, "invalid_request")

    app.include_router(router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(feeds.router)
    app.include_router(items.router)
    return app


app = create_app(load_settings())
