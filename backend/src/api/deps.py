"""What routes share: errors, the database, the clock and the session."""

import sqlite3
from collections.abc import Callable, Generator
from contextlib import closing
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request

from adapters.auth_store import User, session_user
from adapters.config import Settings
from adapters.db import connect
from adapters.services import Post
from core.auth import token_hash
from core.fetch import LinkFetch

SESSION_COOKIE = "__Host-session"
CHALLENGE_COOKIE = "__Host-challenge"


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, details: dict[str, int | str] | None = None
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        # Further fields of the answer, next to "error".
        self.details = details


@dataclass(frozen=True)
class Context:
    settings: Settings
    post: Post
    now: Callable[[], int]
    fetch: LinkFetch
    # Users whose page is being fetched for a save: one at a time each.
    saving: set[int] = field(default_factory=set[int])
    # Users whose page is being fetched for the reader: also one at a time each.
    reading: set[int] = field(default_factory=set[int])


def context(request: Request) -> Context:
    return request.app.state.context


Ctx = Annotated[Context, Depends(context)]


def database(ctx: Ctx) -> Generator[sqlite3.Connection]:
    # Opened and used in different worker threads, but only by one at a time.
    with closing(connect(ctx.settings.database_path, check_same_thread=False)) as con:
        yield con


Db = Annotated[sqlite3.Connection, Depends(database)]


def current_user(request: Request, ctx: Ctx, con: Db) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    user = token and session_user(con, token_hash(token), ctx.now())
    if not user:
        raise ApiError(401, "unauthorized")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
