"""Cloudflare Python Workers entry point."""

# env bindings are untyped JavaScript objects.
# pyright: reportUnknownMemberType=false

from typing import Any, cast

from workers import asgi

from adapters.collect import collect
from adapters.http import fetch_bytes
from api.app import app

_Asgi = asgi.entrypoint(app)


class Default(_Asgi):
    async def scheduled(self, controller: object, *_: object) -> None:
        env = cast(Any, self.env)
        url = str(env.FEED_URL)
        print(await collect(url, fetch_bytes))
