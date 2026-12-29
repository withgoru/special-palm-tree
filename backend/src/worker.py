"""Cloudflare Python Workers entry point."""

# env bindings are untyped JavaScript objects.
# pyright: reportUnknownMemberType=false

from typing import Any, cast

from workers import asgi

from adapters.collect import SITE_CRON, collect, discover
from adapters.http import fetch_bytes
from api.app import app

_Asgi = asgi.entrypoint(app)


class Default(_Asgi):
    async def scheduled(self, controller: object, *_: object) -> None:
        env = cast(Any, self.env)
        if str(cast(Any, controller).cron) == SITE_CRON:
            print(await discover(str(env.SITE_URL), fetch_bytes))
        else:
            print(await collect(str(env.FEED_URL), fetch_bytes))
