"""Outbound HTTP for URLs that come from users: SSRF-safe GET.

The host is resolved once per connection, every address must be public, and the
TCP connection goes to a checked address. TLS (SNI, certificate) and the Host
header still use the original name. Environment proxies are never used.
"""

import asyncio
import socket
import ssl
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from typing import cast
from urllib.parse import quote, urljoin, urlsplit

import httpcore

from core.feed import FeedError
from core.fetch import Page, Response, Url, fetch_capped, is_public_address

TIMEOUT_SECONDS = 10.0
# Per address, so that one unreachable address does not use up the whole time.
CONNECT_SECONDS = 4.0
# For the check of a name while a save waits.
LOOKUP_SECONDS = 2.0

_HEADERS = [
    ("User-Agent", "special-palm-tree"),
    # Compressed bodies are refused, so the size cap counts decompressed bytes.
    ("Accept-Encoding", "identity"),
]
_HOST_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-._")
_URL_SAFE = "/%:@!$&'()*+,;=[]-._~"
_DEFAULT_PORTS = {"http": 80, "https": 443}
# Loading the trust store blocks the event loop, so it is done once.
_SSL_CONTEXT = ssl.create_default_context()

Resolve = Callable[[str, int], Awaitable[list[str]]]


async def resolve_host(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def names_private_address(url: Url, resolve: Resolve = resolve_host) -> bool:
    """Whether the host of url is known now to lead to an address that is refused.

    Nothing is requested. False without an answer in time: every fetch checks again.
    """
    port = _DEFAULT_PORTS[url.scheme] if not url.port else int(url.port)
    try:
        async with asyncio.timeout(LOOKUP_SECONDS):
            addresses = await resolve(url.host, port)
    except Exception:
        return False
    return not all(map(is_public_address, addresses))


def _ascii_host(host: str) -> str:
    return host.encode("idna").decode("ascii").lower().rstrip(".")


def parse_url(url: str, base: str | None, service_domain: str = "") -> Url:
    """Normalise a URL; raise ValueError if it is malformed or our own domain."""
    url = url.strip()
    if "\\" in url or any(char < " " or char == "\x7f" for char in url):
        raise ValueError("forbidden character")
    parts = urlsplit(urljoin(base, url) if base else url)
    host = parts.hostname or ""
    if "[" in parts.netloc:
        host = f"[{host}]"
    else:
        # No DNS name is longer, and encoding a long one stalls the only process.
        if len(host) > 253:
            raise ValueError("forbidden host")
        host = _ascii_host(host)
        if not set(host) <= _HOST_CHARS:
            raise ValueError("forbidden host")
    if service_domain:
        own = _ascii_host(service_domain.strip())
        if host == own or host.endswith(f".{own}"):
            raise ValueError("own domain")
    # The default port is dropped, so that one feed has one URL.
    default = _DEFAULT_PORTS.get(parts.scheme)
    port = "" if parts.port in (None, default) else str(parts.port)
    href = f"{parts.scheme}://{host}{f':{port}' if port else ''}"
    href += quote(parts.path or "/", safe=_URL_SAFE)
    if parts.query:
        href += f"?{quote(parts.query, safe=_URL_SAFE + '?')}"
    has_userinfo = "@" in parts.netloc
    return Url(href, parts.scheme, host, port, has_userinfo)


def _wire_url(href: str) -> httpcore.URL:
    # httpcore would re-parse a string with urlparse, which drops ";params".
    parts = urlsplit(href)
    target = f"{parts.path}?{parts.query}" if parts.query else parts.path
    return httpcore.URL(
        scheme=parts.scheme,
        host=parts.hostname or "",
        port=parts.port,
        target=target,
    )


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, resolve: Resolve, dial: httpcore.AsyncNetworkBackend) -> None:
        self._resolve = resolve
        self._dial = dial

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await self._resolve(host, port)
        # One bad address rejects the host: it must not depend on the order.
        if not addresses or not all(map(is_public_address, addresses)):
            raise FeedError("blocked_url")
        *others, last = addresses
        for address in others:
            try:
                return await self._dial.connect_tcp(address, port, timeout=timeout)
            except httpcore.ConnectError, httpcore.ConnectTimeout:
                continue
        return await self._dial.connect_tcp(last, port, timeout=timeout)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


async def fetch_page(
    url: str,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    stop: Callable[[Url], bool] | None = None,
    head_only: bool = False,
    service_domain: str = "",
    resolve: Resolve = resolve_host,
    dial: httpcore.AsyncNetworkBackend | None = None,
    ssl_context: ssl.SSLContext | None = None,
) -> Page:
    """GET a public http(s) URL. Raise FeedError with a classification code.

    etag and last_modified make the request conditional.
    stop and head_only: see fetch_capped.

    resolve, dial and ssl_context exist for tests; application code leaves them.
    The address check is not replaceable.
    """
    # httpcore types this export as a union with its missing-extra stand-in.
    dial = dial or cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())
    backend = _PinnedBackend(resolve, dial)

    conditions = [
        (name, value)
        for name, value in (
            ("If-None-Match", etag),
            ("If-Modified-Since", last_modified),
        )
        if value
    ]

    def parse(href: str, base: str | None) -> Url:
        return parse_url(href, base, service_domain)

    try:
        # One deadline for DNS, redirects and the body.
        async with asyncio.timeout(TIMEOUT_SECONDS):
            # No keep-alive: every hop resolves and checks again.
            async with httpcore.AsyncConnectionPool(
                ssl_context=ssl_context or _SSL_CONTEXT,
                max_keepalive_connections=0,
                network_backend=backend,
            ) as pool:

                @asynccontextmanager
                async def request(href: str) -> AsyncGenerator[Response]:
                    async with pool.stream(
                        "GET",
                        _wire_url(href),
                        headers=[
                            ("Host", urlsplit(href).netloc),
                            *_HEADERS,
                            *conditions,
                        ],
                        extensions={"timeout": {"connect": CONNECT_SECONDS}},
                    ) as response:
                        headers = {
                            name.lower(): value for name, value in response.headers
                        }
                        encodings = [
                            value.strip().lower()
                            for name, value in response.headers
                            if name.lower() == b"content-encoding"
                        ]
                        if response.status == 200 and any(
                            value not in (b"", b"identity") for value in encodings
                        ):
                            raise FeedError("unsupported_encoding")

                        def text(name: bytes) -> str | None:
                            value = headers.get(name)
                            return value.decode("utf-8", "replace") if value else None

                        yield Response(
                            status=response.status,
                            location=text(b"location"),
                            chunks=response.aiter_stream(),
                            etag=text(b"etag"),
                            last_modified=text(b"last-modified"),
                            retry_after=text(b"retry-after"),
                            content_type=text(b"content-type"),
                        )

                return await fetch_capped(
                    url,
                    parse,
                    request,
                    bool(conditions),
                    stop=stop,
                    head_only=head_only,
                )
    except TimeoutError as error:
        raise FeedError("timeout") from error


async def fetch_bytes(
    url: str,
    *,
    service_domain: str = "",
    resolve: Resolve = resolve_host,
    dial: httpcore.AsyncNetworkBackend | None = None,
    ssl_context: ssl.SSLContext | None = None,
) -> bytes:
    """The body of fetch_page."""
    page = await fetch_page(
        url,
        service_domain=service_domain,
        resolve=resolve,
        dial=dial,
        ssl_context=ssl_context,
    )
    return page.body


def error_code(error: Exception) -> str:
    """A code for a failed fetch or parse. It never quotes the URL or content."""
    if isinstance(error, FeedError):
        return error.code
    if isinstance(error, httpcore.TimeoutException):
        return "timeout"
    if isinstance(error, (httpcore.NetworkError, httpcore.ProtocolError, OSError)):
        return "network"
    return "failed"
