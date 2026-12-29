"""Workers fetch and URL bindings for core.fetch."""

# The js and pyodide modules exist only inside the Workers runtime.
# pyright: reportMissingImports=false, reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false, reportUnknownArgumentType=false

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from js import URL, AbortSignal, Object, fetch
from pyodide.ffi import to_js

from core.fetch import Response, Url, fetch_capped

TIMEOUT_MS = 10_000


def _parse(url: str, base: str | None) -> Url:
    parsed: Any = URL.new(url, base) if base else URL.new(url)
    return Url(
        href=str(parsed.href),
        scheme=str(parsed.protocol).removesuffix(":"),
        host=str(parsed.hostname),
        port=str(parsed.port),
        has_userinfo=bool(parsed.username or parsed.password),
    )


async def _chunks(reader: Any) -> AsyncIterator[bytes]:
    while reader is not None:
        result: Any = await reader.read()
        if result.done:
            return
        yield result.value.to_bytes()


async def fetch_bytes(url: str) -> bytes:
    # One signal for the whole exchange: redirects and body reads included.
    signal: Any = AbortSignal.timeout(TIMEOUT_MS)

    @asynccontextmanager
    async def request(href: str) -> AsyncGenerator[Response]:
        options = to_js(
            {"redirect": "manual", "signal": signal},
            dict_converter=Object.fromEntries,
        )
        response: Any = await fetch(href, options)
        reader: Any = response.body.getReader() if response.body else None
        try:
            location: Any = response.headers.get("location")
            yield Response(
                status=int(response.status),
                location=str(location) if location else None,
                chunks=_chunks(reader),
            )
        finally:
            if reader is not None:
                await reader.cancel()

    return await fetch_capped(url, _parse, request)
