"""Fetch policy: allowed targets, manual redirects and a body size cap."""

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Protocol

from core.feed import FeedError

MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3
# A longer or non-ASCII ETag or Last-Modified is not kept.
MAX_VALIDATOR = 1000

_GLOBAL_UNICAST = ip_network("2000::/3")
# Inside ranges that ipaddress may call global, but that tunnel or relay to IPv4.
_TRANSITION = (
    ip_network("192.88.99.0/24"),  # 6to4 relay anycast
    ip_network("2001::/32"),  # Teredo
    ip_network("2002::/16"),  # 6to4
)
# WHATWG reads a host that ends in a number as IPv4: 2130706433, 0x7f.1, ...
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")
# With <body>, so that a "</head>" written inside a script rarely counts.
_HEAD_END = re.compile(rb"</head\s*>\s*<body[\s/>]", re.IGNORECASE)


@dataclass(frozen=True)
class Url:
    """A parsed URL with a lower-case ASCII host."""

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
    etag: str | None = None
    last_modified: str | None = None
    retry_after: str | None = None
    content_type: str | None = None


@dataclass(frozen=True)
class Page:
    url: str  # after redirects, for resolving relative links
    body: bytes
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False  # 304: the body is empty
    content_type: str | None = None  # the header as received


class Stopped(FeedError):
    """A target that the caller does not want requested."""

    def __init__(self, url: str) -> None:
        super().__init__("not_read")
        # Not part of the message, which could be logged.
        self.url = url


class LinkFetch(Protocol):
    def __call__(
        self,
        url: str,
        *,
        stop: Callable[[Url], bool] | None = None,
        head_only: bool = False,
    ) -> Awaitable[Page]: ...


class ConditionalFetch(Protocol):
    def __call__(
        self, url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Awaitable[Page]: ...


Parse = Callable[[str, str | None], Url]
Request = Callable[[str], AbstractAsyncContextManager[Response]]
Fetch = Callable[[str], Awaitable[Page]]


def is_allowed(url: Url) -> bool:
    host = url.host.rstrip(".").lower()
    if url.scheme not in ("http", "https") or url.has_userinfo:
        return False
    if url.port not in ("", "80", "443"):
        return False
    # A dotless host covers "localhost" and other internal names.
    if "." not in host or host.endswith(".localhost"):
        return False
    # IP literals are never allowed, whatever the notation.
    if host.startswith("[") or ":" in host:
        return False
    return not _NUMERIC_LABEL.fullmatch(host.rsplit(".", 1)[-1])


def is_public_address(address: str) -> bool:
    """Whether a resolved address is globally routable unicast."""
    try:
        ip = ip_address(address)
    except ValueError:
        return False
    # Outside 2000::/3 are loopback, ULA, link-local, IPv4-mapped, NAT64, etc.
    if isinstance(ip, IPv6Address) and ip not in _GLOBAL_UNICAST:
        return False
    if any(ip in network for network in _TRANSITION):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _validator(value: str | None) -> str | None:
    """A value that can be stored and sent back in a request header."""
    if not value or len(value) > MAX_VALIDATOR:
        return None
    return value if value.isascii() and value.isprintable() else None


async def _read_capped(chunks: AsyncIterator[bytes], limit: int) -> bytes:
    body = bytearray()
    async for chunk in chunks:
        body += chunk
        if len(body) > limit:
            raise FeedError("too_large")
    return bytes(body)


async def _read_head(chunks: AsyncIterator[bytes], limit: int) -> bytes:
    """The start of a body: at least its <head>, and no more than limit."""
    body = bytearray()
    async for chunk in chunks:
        seen = max(len(body) - 32, 0)  # the mark may span two chunks
        body += chunk
        if len(body) >= limit or _HEAD_END.search(body, seen):
            break
    return bytes(body[:limit])


async def fetch_capped(
    url: str,
    parse: Parse,
    request: Request,
    conditional: bool = False,
    *,
    stop: Callable[[Url], bool] | None = None,
    head_only: bool = False,
) -> Page:
    """GET url, checking every redirect target before following it.

    304 is a success only if the request was conditional.
    Stopped is raised, before the request, for a target that stop accepts.
    head_only: a long body is cut after its <head> or at the limit, not refused.
    """
    base: str | None = None
    for _ in range(MAX_REDIRECTS + 1):
        try:
            target = parse(url, base)
        except Exception as error:
            raise FeedError("blocked_url") from error
        if not is_allowed(target):
            raise FeedError("blocked_url")
        if stop and stop(target):
            raise Stopped(target.href)
        async with request(target.href) as response:
            if response.status in (301, 302, 303, 307, 308) and response.location:
                url, base = response.location, target.href
                continue
            not_modified = conditional and response.status == 304
            if response.status != 200 and not not_modified:
                wait = response.retry_after if response.status in (429, 503) else None
                raise FeedError(f"http_{response.status}", wait)
            read = _read_head if head_only else _read_capped
            body = b"" if not_modified else await read(response.chunks, MAX_BYTES)
            return Page(
                target.href,
                body,
                _validator(response.etag),
                _validator(response.last_modified),
                not_modified,
                response.content_type,
            )
    raise FeedError("too_many_redirects")
