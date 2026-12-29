"""Fetch policy: allowed targets, manual redirects and a body size cap."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from ipaddress import ip_address

from core.feed import FeedError

MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3


@dataclass(frozen=True)
class Url:
    """A URL already normalised by the same WHATWG parser that fetch uses."""

    href: str
    scheme: str
    host: str
    port: str  # empty for the scheme's default port
    has_userinfo: bool


@dataclass(frozen=True)
class Response:
    status: int
    location: str | None
    chunks: AsyncIterator[bytes]


Parse = Callable[[str, str | None], Url]
Request = Callable[[str], AbstractAsyncContextManager[Response]]
Fetch = Callable[[str], Awaitable[bytes]]


def is_allowed(url: Url) -> bool:
    host = url.host.rstrip(".").lower()
    if url.scheme not in ("http", "https") or url.has_userinfo:
        return False
    if url.port not in ("", "80", "443"):
        return False
    # A dotless host covers "localhost" and other internal names.
    if "." not in host or host.endswith(".localhost") or host.startswith("["):
        return False
    try:
        ip_address(host)
    except ValueError:
        return True
    return False


async def _read_capped(chunks: AsyncIterator[bytes], limit: int) -> bytes:
    body = bytearray()
    async for chunk in chunks:
        body += chunk
        if len(body) > limit:
            raise FeedError("too_large")
    return bytes(body)


async def fetch_capped(url: str, parse: Parse, request: Request) -> bytes:
    """GET url, checking every redirect target before following it."""
    base: str | None = None
    for _ in range(MAX_REDIRECTS + 1):
        try:
            target = parse(url, base)
        except Exception as error:
            raise FeedError("blocked_url") from error
        if not is_allowed(target):
            raise FeedError("blocked_url")
        async with request(target.href) as response:
            if response.status in (301, 302, 303, 307, 308) and response.location:
                url, base = response.location, target.href
                continue
            if response.status != 200:
                raise FeedError(f"http_{response.status}")
            return await _read_capped(response.chunks, MAX_BYTES)
    raise FeedError("too_many_redirects")
