from core.discovery import find_feed_links
from core.fetch import MAX_BYTES

RSS = b'<link rel="alternate" type="application/rss+xml" href="/feed">'


def test_finds_rss_and_atom_links_in_order() -> None:
    page = (
        b"<html><head>"
        + RSS
        + b'<LINK REL="Alternate" TYPE="APPLICATION/ATOM+XML" HREF="a.xml?x=1&amp;y=2">'
        + b"</head></html>"
    )

    assert find_feed_links(page) == ["/feed", "a.xml?x=1&y=2"]


def test_ignores_other_links() -> None:
    page = (
        b"<head>"
        b'<link rel="stylesheet" type="application/rss+xml" href="/a">'
        b'<link rel="alternate" type="text/html" href="/b">'
        b'<link rel="alternate" type="application/rss+xml">'
        b"<link rel href>"
        b"<!-- " + RSS + b" -->"
        b"<script>'" + RSS + b"'</script>"
        b"</head>"
    )

    assert find_feed_links(page) == []


def test_stops_at_the_end_of_head() -> None:
    assert find_feed_links(b"<head></head>" + RSS) == []
    assert find_feed_links(b"<body>" + RSS) == []


def test_size_cap() -> None:
    assert find_feed_links(b" " * MAX_BYTES + RSS) == []


def test_broken_input() -> None:
    assert find_feed_links(b"\xff<head><![x<link <" + RSS) in ([], ["/feed"])
