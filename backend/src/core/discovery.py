"""Feed autodiscovery: the RSS/Atom links declared in a page's <head>."""

from html.parser import HTMLParser

from core.fetch import MAX_BYTES

_FEED_TYPES = ("application/rss+xml", "application/atom+xml")


class _EndOfHead(Exception):
    pass


class _FeedLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            raise _EndOfHead
        if tag != "link":
            return
        values = {name: (value or "").strip() for name, value in attrs}
        if (
            "alternate" in values.get("rel", "").lower().split()
            and values.get("type", "").lower() in _FEED_TYPES
            and values.get("href")
        ):
            self.hrefs.append(values["href"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            raise _EndOfHead


def find_feed_links(data: bytes) -> list[str]:
    """Return hrefs in document order, unresolved and unchecked.

    A caller that fetches one must resolve it against the page URL and pass it
    through the same fetch checks as user input.
    """
    parser = _FeedLinks()
    try:
        parser.feed(data[:MAX_BYTES].decode("utf-8", errors="replace"))
        parser.close()
    except _EndOfHead:
        pass
    return parser.hrefs
