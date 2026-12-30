"""Saved URLs: limits, the stored form of an address and the title of a page."""

import codecs
import hashlib
import re
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

from core.feed import FeedError
from core.fetch import MAX_BYTES, Fetch, Parse
from core.items import MAX_URL, clean_title
from core.subscribe import normalize_url, off_loop

MAX_SAVED = 500
SAVES_PER_HOUR = 30
SAVE_WINDOW = 60 * 60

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


def saved_address(url: str, parse: Parse) -> str:
    """The stored form of a typed address, or FeedError("blocked_url")."""
    address = with_fragment(normalize_url(url, parse), url)
    if len(address) > MAX_URL:
        raise FeedError("blocked_url")
    return address


def saved_key(address: str) -> str:
    return hashlib.sha256(address.encode("utf-8", errors="replace")).hexdigest()


class _Found(Exception):
    pass


class _Title(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.inside = False
        # An icon in the body has a <title> of its own.
        self.drawings = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "svg":
            self.drawings += 1
        elif tag == "title" and not self.drawings:
            self.inside = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg":
            self.drawings = max(self.drawings - 1, 0)
        elif tag == "title" and self.inside:
            raise _Found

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


def page_title(data: bytes) -> str:
    """The <title> of an HTML document as one line of text, else empty."""
    data = data[:MAX_BYTES]
    if b"<title" not in data.lower():
        return ""
    text = _decode(data)
    if text is None:
        return ""
    parser = _Title()
    try:
        parser.feed(text)
        parser.close()
    except _Found:
        pass
    title = clean_title("".join(parser.parts))
    return "" if "\ufffd" in title else title


async def find_title(address: str, fetch: Fetch) -> str:
    """Empty if there is none to be had. A forbidden target is still refused."""
    try:
        page = await fetch(address)
        return await off_loop(page_title, page.body)
    except FeedError as error:
        if error.code == "blocked_url":
            raise
    except Exception:  # noqa: S110 (the message could quote the address)
        pass
    return ""
