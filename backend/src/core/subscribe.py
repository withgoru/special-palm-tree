"""Subscription limits and finding the feed behind an address."""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urljoin

from core.discovery import find_feed_links
from core.feed import Feed, FeedError, read_feed
from core.fetch import Fetch, Page, Parse, Url, is_allowed
from core.items import MAX_URL, clean_title

MAX_FEEDS_PER_USER = 20
MAX_FEEDS = 90
ADDS_PER_DAY = 30
# At most this many documents are parsed at once; the rest wait in line. Not an
# asyncio.Semaphore, which is bound to one event loop.
MAX_PARSES = 2
_parsers = ThreadPoolExecutor(MAX_PARSES, thread_name_prefix="parse")


@dataclass(frozen=True)
class Found:
    url: str
    title: str


def normalize_url(url: str, parse: Parse, base: str | None = None) -> str:
    """The stored form of an address, or FeedError("blocked_url")."""
    try:
        target: Url = parse(url, base)
    except ValueError as error:
        raise FeedError("blocked_url") from error
    if not is_allowed(target) or len(target.href) > MAX_URL:
        raise FeedError("blocked_url")
    return target.href


def looks_like_html(data: bytes) -> bool:
    """Whether the document, past comments and declarations, starts as HTML."""
    head = data[:65536].lower()
    position = 3 if head.startswith(b"\xef\xbb\xbf") else 0
    while True:
        while head[position : position + 1].isspace():
            position += 1
        for opening, closing in ((b"<!--", b"-->"), (b"<?", b"?>")):
            if head.startswith(opening, position):
                end = head.find(closing, position + len(opening))
                if end < 0:
                    return False
                position = end + len(closing)
                break
        else:
            return head.startswith((b"<!doctype html", b"<html", b"<head"), position)


async def _off_loop[T](parse: Callable[[bytes], T], data: bytes) -> T:
    # Up to 1 MB of parsing would stall every other request.
    return await asyncio.get_running_loop().run_in_executor(_parsers, parse, data)


def _found(url: str, feed: Feed) -> Found:
    return Found(url, clean_title(feed.title))


async def find_feed(
    url: str,
    fetch: Fetch,
    parse: Parse,
    known: Callable[[str], bool],
) -> Found:
    """The feed at url, or the first one that its HTML page declares.

    One link is followed once. A declared feed that is already stored (`known`)
    is not fetched.
    """
    page: Page = await fetch(url)
    try:
        return _found(url, await _off_loop(read_feed, page.body))
    except FeedError:
        if not looks_like_html(page.body):
            raise
    links = await _off_loop(find_feed_links, page.body)
    # Longer ones could not be stored, and IDNA is slow on a long host.
    links = [link for link in links if len(link) <= MAX_URL]
    if not links:
        raise FeedError("feed_not_found")
    try:
        href = urljoin(page.url, links[0])
    except ValueError as error:
        raise FeedError("blocked_url") from error
    feed_url = normalize_url(href, parse)
    if await asyncio.to_thread(known, feed_url):
        return Found(feed_url, "")
    target = await fetch(feed_url)
    try:
        return _found(feed_url, await _off_loop(read_feed, target.body))
    except FeedError as error:
        # A page's doctype would otherwise be reported as a forbidden DTD.
        if looks_like_html(target.body):
            raise FeedError("not_feed") from error
        raise
