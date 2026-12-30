import pytest

from core import items
from core.feed import FeedItem, read_feed
from core.items import FIRST_ITEMS, Row, dedupe_key, first_rows, parse_date
from core.subscribe import looks_like_html
from core.text import html_to_text

BASE = "https://example.com/blog/feed.xml"


@pytest.mark.parametrize(
    "value",
    [
        "Thu, 01 Jan 1970 00:01:00 +0000",
        "Thu, 01 Jan 1970 09:01:00 +0900",
        "1970-01-01T00:01:00Z",
        "1970-01-01T00:01:00",
    ],
)
def test_dates(value: str) -> None:
    assert parse_date(value) == 60


@pytest.mark.parametrize("value", ["", "soon", "9999-99-99", "1960-01-01T00:00:00Z"])
def test_bad_dates(value: str) -> None:
    assert parse_date(value) is None


def test_dedupe_key_prefers_guid_then_link_then_title_and_date() -> None:
    assert dedupe_key(FeedItem("g", "l", "a")) == dedupe_key(FeedItem("g", "m", "b"))
    assert dedupe_key(FeedItem("", "l", "a")) == dedupe_key(FeedItem("", "l", "b"))
    one = dedupe_key(FeedItem("", "", "a", published="1"))
    assert one != dedupe_key(FeedItem("", "", "a", published="2"))
    assert len(one) == 64


def test_text_is_extracted_from_html() -> None:
    html = "<p>a &amp; b</p><script>x()</script><style>p{}</style><b>c</b>d"

    assert html_to_text(html) == "a & b cd"


def test_rows_clean_values() -> None:
    feed = read_feed(
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>1</id>'
        b'<link href="../1"/><title type="html">&lt;b&gt;T&lt;/b&gt;</title>'
        b"<summary>&lt;p&gt;S&lt;/p&gt;</summary>"
        b"<updated>1970-01-01T00:01:00Z</updated></entry>"
        b'<entry><id>2</id><link href="javascript:alert(1)"/>'
        b"<title>Use &lt;div&gt;</title></entry></feed>"
    )

    # Not every item is dated, so the first one in the feed is the most recent.
    assert first_rows(feed.items, BASE) == [
        Row(dedupe_key(feed.items[1]), title="Use <div>"),
        Row(dedupe_key(feed.items[0]), "https://example.com/1", "T", "S", 60),
    ]


def test_only_the_most_recent_keep_content() -> None:
    # Oldest first in the document, and one item twice.
    items = [
        FeedItem(str(n), "", f"t{n}", published=f"1970-01-01T00:{n:02}:00Z")
        for n in range(FIRST_ITEMS + 2)
    ]
    rows = first_rows([*items, items[0]], BASE)

    assert len(rows) == FIRST_ITEMS + 2
    assert [row.title for row in rows[:3]] == ["", "", "t2"]
    assert rows[-1].title == f"t{FIRST_ITEMS + 1}"
    assert rows[0] == Row(dedupe_key(items[0]))


@pytest.mark.parametrize(
    "data",
    [
        b"<!DOCTYPE html><html>",
        b"\xef\xbb\xbf\n <!-- c --> <HTML lang=ko>",
        b'<?xml version="1.0"?><!DOCTYPE html PUBLIC "x" "y">',
        b"<head></head>",
    ],
)
def test_html_is_recognised(data: bytes) -> None:
    assert looks_like_html(data)


@pytest.mark.parametrize(
    "data", [b"", b"{}", b"<rss>", b"<!-- <html>", b"<!DOCTYPE rss><html>"]
)
def test_other_documents_are_not_html(data: bytes) -> None:
    assert not looks_like_html(data)


def test_an_unreadable_item_is_only_marked_as_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_: str) -> str:
        raise AssertionError

    monkeypatch.setattr(items, "html_to_text", fail)

    assert items.first_rows([FeedItem("g", "/a", "t")], "https://example.com/") == [
        Row(dedupe_key(FeedItem("g", "", "")))
    ]
