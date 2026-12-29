import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urljoin, urlsplit

import pytest

from adapters.collect import collect
from core.feed import FeedError
from core.fetch import MAX_BYTES, Response, Url, fetch_capped, is_allowed

START = "https://example.com/feed"


def parse(url: str, base: str | None) -> Url:
    href = urljoin(base, url) if base else url
    parts = urlsplit(href)
    return Url(
        href,
        parts.scheme,
        parts.hostname or "",
        str(parts.port or ""),
        parts.username is not None,
    )


def run(pages: dict[str, tuple[int, str | None, list[bytes]]]) -> bytes:
    async def chunks(parts: list[bytes]) -> AsyncIterator[bytes]:
        for part in parts:
            yield part

    @asynccontextmanager
    async def request(href: str) -> AsyncGenerator[Response]:
        status, location, parts = pages[href]
        yield Response(status, location, chunks(parts))

    return asyncio.run(fetch_capped(START, parse, request))


def code_of(pages: dict[str, tuple[int, str | None, list[bytes]]]) -> str:
    with pytest.raises(FeedError) as error:
        run(pages)
    return error.value.code


@pytest.mark.parametrize(
    ("scheme", "host", "port", "userinfo", "allowed"),
    [
        ("https", "example.com", "", False, True),
        ("http", "example.com.", "443", False, True),
        ("ftp", "example.com", "", False, False),
        ("https", "example.com", "8080", False, False),
        ("https", "example.com", "", True, False),
        ("https", "localhost", "", False, False),
        ("https", "localhost.", "", False, False),
        ("https", "a.localhost", "", False, False),
        ("https", "intranet", "", False, False),
        ("http", "127.0.0.1", "", False, False),
        ("http", "169.254.169.254", "", False, False),
        ("http", "[::1]", "", False, False),
        ("http", "0x7f.1", "", False, False),
        ("http", "127.1", "", False, False),
    ],
)
def test_is_allowed(
    scheme: str, host: str, port: str, userinfo: bool, allowed: bool
) -> None:
    assert is_allowed(Url("", scheme, host, port, userinfo)) is allowed


def test_follows_a_safe_relative_redirect() -> None:
    pages: dict[str, tuple[int, str | None, list[bytes]]] = {
        START: (301, "/new", []),
        "https://example.com/new": (200, None, [b"a", b"b"]),
    }

    assert run(pages) == b"ab"


def test_blocks_an_unsafe_redirect_without_requesting_it() -> None:
    assert code_of({START: (302, "http://127.0.0.1/", [])}) == "blocked_url"


def test_redirect_limit() -> None:
    assert code_of({START: (302, START, [])}) == "too_many_redirects"


def test_size_cap() -> None:
    body = [b"x" * MAX_BYTES, b"x"]

    assert code_of({START: (200, None, body)}) == "too_large"


def test_http_error() -> None:
    assert code_of({START: (503, None, [])}) == "http_503"


def test_collect_reports_counts_only() -> None:
    async def fetch(url: str) -> bytes:
        return b"<rss><channel><item><title>secret</title></item></channel></rss>"

    assert asyncio.run(collect(START, fetch)) == "feed status=ok bytes=64 items=1"


def test_collect_hides_error_messages() -> None:
    async def fetch(url: str) -> bytes:
        raise OSError(url)

    assert asyncio.run(collect(START, fetch)) == "feed status=failed error=OSError"
