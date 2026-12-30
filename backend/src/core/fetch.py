"""Fetch policy: allowed targets, manual redirects and a body size cap."""

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network

from core.feed import FeedError

MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3

_GLOBAL_UNICAST = ip_network("2000::/3")
# Inside ranges that ipaddress may call global, but that tunnel or relay to IPv4.
_TRANSITION = (
    ip_network("192.88.99.0/24"),  # 6to4 relay anycast
    ip_network("2001::/32"),  # Teredo
    ip_network("2002::/16"),  # 6to4
)
# WHATWG reads a host that ends in a number as IPv4: 2130706433, 0x7f.1, ...
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")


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


@dataclass(frozen=True)
class Page:
    url: str  # after redirects, for resolving relative links
    body: bytes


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


async def _read_capped(chunks: AsyncIterator[bytes], limit: int) -> bytes:
    body = bytearray()
    async for chunk in chunks:
        body += chunk
        if len(body) > limit:
            raise FeedError("too_large")
    return bytes(body)


async def fetch_capped(url: str, parse: Parse, request: Request) -> Page:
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
            body = await _read_capped(response.chunks, MAX_BYTES)
            return Page(target.href, body)
    raise FeedError("too_many_redirects")
