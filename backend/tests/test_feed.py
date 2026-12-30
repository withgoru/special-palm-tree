import pytest

from core.feed import MAX_ITEMS, FeedError, FeedItem, parse_feed, read_feed


def test_rss() -> None:
    data = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>c</title>
    <item><guid>g1</guid><link>https://example.com/1</link>
    <title>A &amp; B</title></item>
    <item><title><![CDATA[second]]></title></item></channel></rss>"""

    assert parse_feed(data) == [
        FeedItem("g1", "https://example.com/1", "A & B"),
        FeedItem("", "", "second"),
    ]


def test_atom_uses_the_alternate_link() -> None:
    data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>i1</id>
    <link rel="self" href="https://example.com/self"/>
    <link href="https://example.com/1"/><title>T</title></entry></feed>"""

    assert parse_feed(data) == [FeedItem("i1", "https://example.com/1", "T")]


def test_rss1() -> None:
    data = b"""<rdf:RDF xmlns="http://purl.org/rss/1.0/"
    xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <item><title>T</title><link>https://example.com/1</link></item></rdf:RDF>"""

    assert parse_feed(data) == [FeedItem("", "https://example.com/1", "T")]


def test_item_limit() -> None:
    data = b"<rss><channel>" + b"<item/>" * (MAX_ITEMS + 1) + b"</channel></rss>"

    assert len(parse_feed(data)) == MAX_ITEMS


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b'<!DOCTYPE r [<!ENTITY a "aaaa">]><rss>&a;</rss>', "dtd_forbidden"),
        (
            b'<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss>&x;</rss>',
            "dtd_forbidden",
        ),
        (b"<rss>&undefined;</rss>", "invalid_xml"),
        (b"<rss><channel>", "invalid_xml"),
        (b'<?xml version="1.0" encoding="nope"?><rss/>', "invalid_xml"),
        (b"<html></html>", "not_feed"),
        (b'<?xml version="1.0" encoding="euc-kr"?><rss>\xff</rss>', "invalid_xml"),
        (
            b'<?xml version="1.0" encoding="EUC-KR"?><!DOCTYPE r [<!ENTITY a "b">]>'
            b"<rss>&a;</rss>",
            "dtd_forbidden",
        ),
    ],
)
def test_rejected(data: bytes, code: str) -> None:
    with pytest.raises(FeedError) as error:
        parse_feed(data)

    assert error.value.code == code


@pytest.mark.parametrize("name", ["euc-kr", "EUC-KR", "ks_c_5601-1987", "cp949"])
def test_korean_encodings(name: str) -> None:
    # "똠" is outside EUC-KR proper, but feeds that declare it use it.
    text = (
        f'<?xml version="1.0" encoding="{name}"?><rss><channel><title>한글 똠</title>'
        "<item><title>새 글</title></item></channel></rss>"
    )

    feed = read_feed(text.encode("cp949"))

    assert feed.title == "한글 똠"
    assert [item.title for item in feed.items] == ["새 글"]
