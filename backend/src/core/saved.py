"""Saved URLs: limits, the stored form of an address and what is known of its page."""

import codecs
import hashlib
import re
from dataclasses import dataclass
from functools import partial
from html.parser import HTMLParser
from urllib.parse import quote, unquote_plus, urlsplit, urlunsplit

from core.feed import FeedError, read_feed
from core.fetch import MAX_BYTES, LinkFetch, Parse, Stopped, Url
from core.items import MAX_SUMMARY, MAX_TITLE, MAX_URL, clean_title
from core.naver import RSS_HOST, blog_post, is_naver, post_url, rss_url
from core.subscribe import normalize_url, off_loop
from core.text import html_to_text

MAX_SAVED = 500
SAVES_PER_HOUR = 30
SAVE_WINDOW = 60 * 60
# Of a text shared from an app, which holds an address among other words.
MAX_SHARED = 10_000

_ADDRESS = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
# Punctuation of the sentence around an address.
_AFTER = ".,;:!?'…。、，"
_PAIRS = {")": "(", "]": "[", "}": "{"}

# Query parameters that only tell where a visitor came from. utm_* too.
_TRACKING = ("igsh", "igshid", "fbclid", "gclid")
_META = ("og:title", "og:description", "description")
_FRAGMENT_SAFE = "/?%:@!$&'()*+,;=#-._~"
_CHARSET = re.compile(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?([A-Za-z0-9_-]{1,40})")
# An allow list: some codecs of Python take quadratic time.
_ENCODINGS = {
    "utf-8": "utf-8",
    "euc_kr": "cp949",
    "cp949": "cp949",
    "uhc": "cp949",
    "shift_jis": "cp932",
    "cp932": "cp932",
    "euc_jp": "euc_jp",
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "gb18030": "gb18030",
    "big5": "big5",
    "iso8859-1": "cp1252",
    "cp1252": "cp1252",
}
_ALIASES = {
    "ks_c_5601-1987": "cp949",
    "x-windows-949": "cp949",
    "ms949": "cp949",
    "windows-949": "cp949",
}


def with_fragment(href: str, url: str) -> str:
    """href, a normalized form of url, with url's fragment: it can name a post."""
    fragment = urlsplit(url.strip()).fragment
    if not fragment:
        return href
    return f"{href}#{quote(fragment, safe=_FRAGMENT_SAFE, errors='replace')}"


def _is_tracking(parameter: str) -> bool:
    name = unquote_plus(parameter.partition("=")[0]).lower()
    return name.startswith("utm_") or name in _TRACKING


def canonical_address(href: str) -> str:
    """One form for the addresses of one page. href is a normalized address."""
    if post := blog_post(href):
        return post_url(*post)
    parts = urlsplit(href)
    parameters = parts.query.split("&")
    kept = [p for p in parameters if not _is_tracking(p)]
    if len(kept) == len(parameters):
        return href
    return urlunsplit(parts._replace(query="&".join(kept)))


def shared_address(text: str) -> str:
    """The first address in a shared text. The text itself if it is one or has none."""
    text = text.strip()
    found = _ADDRESS.search(text)
    # A bare address stays as typed, as on the screen.
    if found is None or found[0] == text:
        return text
    address = found[0]
    while address:
        last = address[-1]
        opening = _PAIRS.get(last)
        unpaired = opening and address.count(opening) < address.count(last)
        if last not in _AFTER and not unpaired:
            break
        address = address[:-1]
    return address


def saved_address(url: str, parse: Parse) -> str:
    """The stored form of a typed address, or FeedError("blocked_url")."""
    address = canonical_address(with_fragment(normalize_url(url, parse), url))
    if len(address) > MAX_URL:
        raise FeedError("blocked_url")
    return address


def saved_key(address: str) -> str:
    return hashlib.sha256(address.encode("utf-8", errors="replace")).hexdigest()


class _Found(Exception):
    pass


class _Page(HTMLParser):
    """The first <title>, and the <meta> values of the <head>."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.meta: dict[str, str] = {}
        self.inside = False
        self.titled = False
        self.head_over = False
        # An icon in the body has a <title> of its own.
        self.drawings = 0

    def _done(self) -> None:
        if self.titled and self.head_over:
            raise _Found

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "svg":
            self.drawings += 1
        elif tag == "title" and not self.drawings and not self.titled:
            self.inside = True
        elif tag == "body":
            self.head_over = True
            self._done()
        elif tag == "meta" and not self.head_over:
            values = {name: value or "" for name, value in attrs}
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "")
            if key in _META and content.strip():
                self.meta.setdefault(key, content)

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg":
            self.drawings = max(self.drawings - 1, 0)
        elif tag == "title" and self.inside:
            self.inside = False
            self.titled = True
            self._done()
        elif tag == "head":
            self.head_over = True
            self._done()

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.parts.append(data)


def _decode(data: bytes) -> str | None:
    """By the declared encoding, else UTF-8. None if it does not fit."""
    declared = _CHARSET.search(data[:65536])
    encoding = "utf-8"
    if declared:
        name = declared[1].decode("ascii").lower()
        try:
            name = _ALIASES.get(name) or codecs.lookup(name).name
        except LookupError:
            pass
        encoding = _ENCODINGS.get(name, "utf-8")
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        # A few bad bytes are common; many mean that the encoding is another one.
        text = data.decode(encoding, errors="replace")
        return text if text.count("\ufffd") * 100 < len(text) else None


def _line(text: str, limit: int) -> str:
    line = " ".join(text.split())[:limit]
    return "" if "\ufffd" in line else line


def page_info(data: bytes) -> tuple[str, str]:
    """Title and description of an HTML document, each one line, else empty."""
    data = data[:MAX_BYTES]
    lower = data.lower()
    if b"<title" not in lower and b"<meta" not in lower:
        return "", ""
    text = _decode(data)
    if text is None:
        return "", ""
    parser = _Page()
    try:
        parser.feed(text)
        parser.close()
    except _Found:
        pass
    meta = parser.meta
    title = _line(meta.get("og:title", ""), MAX_TITLE) or _line(
        "".join(parser.parts), MAX_TITLE
    )
    summary = _line(meta.get("og:description", ""), MAX_SUMMARY) or _line(
        meta.get("description", ""), MAX_SUMMARY
    )
    return title, summary


def rss_info(number: str, data: bytes) -> tuple[str, str]:
    """Title and summary of a Naver post in its blog's feed, else empty."""
    for item in read_feed(data).items:
        post = blog_post(item.link) or blog_post(item.guid)
        if post and post[1] == number:
            return (
                clean_title(item.title, item.title_is_html),
                html_to_text(item.summary)[:MAX_SUMMARY],
            )
    return "", ""


def _in_naver(url: Url) -> bool:
    return is_naver(url.host)


def _beyond_rss(url: Url) -> bool:
    return url.host != RSS_HOST


@dataclass(frozen=True)
class Link:
    """What is stored for a saved address. title and summary may be empty."""

    address: str
    title: str = ""
    summary: str = ""


async def _naver_link(address: str, target: str, fetch: LinkFetch) -> Link:
    """target: the Naver page that address is or leads to. It is not requested."""
    post = blog_post(target)
    if post is None:
        return Link(address)
    blog, number = post
    stored = post_url(blog, number)
    try:
        feed = await fetch(rss_url(blog), stop=_beyond_rss)
        return Link(stored, *await off_loop(partial(rss_info, number), feed.body))
    except Exception:
        return Link(stored)


async def find_link(address: str, fetch: LinkFetch) -> Link:
    """Read what there is to know of an address. A forbidden target is refused.

    No page of Naver is requested, not even after a redirect.
    """
    try:
        page = await fetch(address, stop=_in_naver, head_only=True)
        return Link(address, *await off_loop(page_info, page.body))
    except Stopped as error:
        return await _naver_link(address, error.url, fetch)
    except FeedError as error:
        if error.code == "blocked_url":
            raise
    except Exception:  # noqa: S110 (the message could quote the address)
        pass
    return Link(address)
