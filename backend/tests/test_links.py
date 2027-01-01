"""Descriptions of saved links, and Naver (issue #92).

Naver cannot be reached from the tests: the feed below follows its published shape.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from test_feeds_api import World, code_of
from test_items_api import feed, get, item
from test_saved import URL, connect_discord, process, save, sent

from adapters.http import parse_url
from core.feed import FeedError
from core.fetch import MAX_BYTES, Page, Response, Url, fetch_capped
from core.items import MAX_SUMMARY
from core.naver import blog_post
from core.saved import canonical_address, page_info, saved_key

POST = "https://blog.naver.com/someone/223000000001"
RSS = "https://rss.blog.naver.com/someone.xml"
SHORT = "https://naver.me/AbCd"
FEED = (
    "<rss><channel><title>blog</title><item>"
    "<title><![CDATA[글 제목]]></title>"
    f"<link><![CDATA[{POST}?fromRss=true&trackingCode=rss]]></link>"
    f"<guid>{POST}</guid>"
    '<description><![CDATA[<img src="x"/>첫 문장 &amp; 둘째]]></description>'
    "</item></channel></rss>"
).encode()


class Web:
    """The real fetch rules over canned answers. requested is what was asked for."""

    def __init__(self) -> None:
        self.requested: list[str] = []
        self.redirects: dict[str, str] = {}
        self.bodies: dict[str, bytes] = {RSS: FEED}

    async def fetch(
        self,
        url: str,
        *,
        stop: Callable[[Url], bool] | None = None,
        head_only: bool = False,
    ) -> Page:
        @asynccontextmanager
        async def request(href: str) -> AsyncGenerator[Response]:
            async def chunks() -> AsyncIterator[bytes]:
                yield self.bodies.get(href, b"")

            self.requested.append(href)
            if href in self.redirects:
                yield Response(302, self.redirects[href], chunks())
            else:
                yield Response(200 if href in self.bodies else 404, None, chunks())

        def parse(href: str, base: str | None) -> Url:
            return parse_url(href, base)

        return await fetch_capped(url, parse, request, stop=stop, head_only=head_only)


def read_saved(world: World, web: Web, client, url: str = URL) -> dict[str, Any]:  # pyright: ignore
    """Save an address, let the job read its page and return what is listed."""
    item_id = save(client, url).json()["id"]  # pyright: ignore
    process(world, web.fetch)
    items = get(client, filter="links")["items"]  # pyright: ignore
    return next(entry for entry in items if entry["id"] == item_id)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def test_the_description_is_stored_listed_and_sent(world: World) -> None:
    web = Web()
    web.bodies["https://example.com/post"] = (
        b'<head><title>page</title><meta property="og:title" content="Shared">'
        b'<meta name="description" content="plain">'
        b'<meta property="og:description" content=" One &amp;\n two "></head>'
    )
    client = world.client(fetch=web.fetch)
    connect_discord(world)

    body = read_saved(world, web, client)

    assert (body["title"], body["summary"]) == ("Shared", "One & two")
    assert get(client, filter="links")["items"] == [body]
    (message,) = sent(world)
    assert message["embeds"][0]["description"] == "One & two"


@pytest.mark.parametrize(
    ("data", "info"),
    [
        (b'<meta name="Description" content="d">', ("", "d")),
        (b'<meta property="og:description" content=" "><title>t</title>', ("t", "")),
        (b'<head></head><body><meta name="description" content="d">', ("", "")),
        (b"<title>a</title><title>b</title>", ("a", "")),
        (
            b'<meta name="description" content="' + b"x" * 2000 + b'">',
            ("", "x" * MAX_SUMMARY),
        ),
    ],
)
def test_page_info(data: bytes, info: tuple[str, str]) -> None:
    assert page_info(data) == info


@pytest.mark.parametrize(
    "typed",
    [
        POST,
        f"{POST}?fromRss=true&trackingCode=rss",
        "http://m.blog.naver.com/someone/223000000001/#top",
        "https://blog.naver.com/PostView.naver?blogId=someone&logNo=223000000001",
        "https://m.blog.naver.com/PostView.naver?logNo=223000000001&blogId=someone",
        "https://blog.naver.com/someone?Redirect=Log&logNo=223000000001",
    ],
)
def test_a_naver_post_is_read_from_the_feed_only(world: World, typed: str) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)

    body = read_saved(world, web, client, typed)

    assert (body["url"], body["title"], body["summary"]) == (
        POST,
        "글 제목",
        "첫 문장 & 둘째",
    )
    assert web.requested == [RSS]
    assert code_of(save(client, POST)) == (409, "already_saved")


@pytest.mark.parametrize(
    "target", [POST, "https://m.blog.naver.com/someone/223000000001"]
)
def test_a_redirect_to_a_naver_post_is_not_requested(world: World, target: str) -> None:
    web = Web()
    web.redirects = {SHORT: "https://link.example/x", "https://link.example/x": target}
    client = world.client(fetch=web.fetch)

    body = read_saved(world, web, client, SHORT)

    assert (body["url"], body["title"]) == (POST, "글 제목")
    assert web.requested == [SHORT, "https://link.example/x", RSS]
    # By the address of the post and by the short link.
    assert code_of(save(client, POST)) == (409, "already_saved")
    assert code_of(save(client, SHORT)) == (409, "already_saved")


def test_a_short_link_to_a_saved_link_keeps_its_own_address(world: World) -> None:
    web = Web()
    web.redirects = {SHORT: POST}
    client = world.client(fetch=web.fetch)
    connect_discord(world)
    first = read_saved(world, web, client, POST)["id"]
    sent(world)

    second = save(client, SHORT).json()["id"]
    process(world, web.fetch)

    rows = world.sql("SELECT id, url, title FROM items WHERE owner_id = 1 ORDER BY id")
    assert [row[:2] for row in rows] == [(first, POST), (second, SHORT)]
    assert rows[1][2] == "글 제목"
    (message,) = sent(world)
    assert message["embeds"][0]["url"] == SHORT


@pytest.mark.parametrize(
    "rss",
    [
        None,
        b"<html></html>",
        b"<rss><channel><item><link>https://blog.naver.com/someone/1</link>"
        b"<title>other</title></item></channel></rss>",
    ],
)
def test_only_the_address_without_a_feed_entry(world: World, rss: bytes | None) -> None:
    web = Web()
    web.bodies = {} if rss is None else {RSS: rss}

    body = read_saved(world, web, world.client(fetch=web.fetch), POST)

    assert (body["url"], body["title"], body["summary"]) == (POST, POST, "")
    assert web.requested == [RSS]


def test_the_feed_may_not_redirect_to_a_page(world: World) -> None:
    web = Web()
    web.redirects = {RSS: POST}

    body = read_saved(world, web, world.client(fetch=web.fetch), POST)

    assert body["title"] == POST
    assert web.requested == [RSS]


@pytest.mark.parametrize(
    "url",
    [
        "https://naver.com/",
        "https://map.naver.com/p/1",
        "https://blog.naver.com/someone",
    ],
)
def test_other_naver_pages_are_not_read(world: World, url: str) -> None:
    web = Web()

    body = read_saved(world, web, world.client(fetch=web.fetch), url)

    assert (body["url"], body["title"]) == (url, url)
    assert web.requested == []


def test_a_short_link_to_another_naver_page_keeps_its_address(world: World) -> None:
    web = Web()
    web.redirects = {SHORT: "https://map.naver.com/p/1"}

    body = read_saved(world, web, world.client(fetch=web.fetch), SHORT)

    assert body["url"] == SHORT
    assert web.requested == [SHORT]


@pytest.mark.parametrize(
    ("url", "address"),
    [
        (
            "https://a.com/p?utm_source=x&id=1&fbclid=y&UTM_medium=z",
            "https://a.com/p?id=1",
        ),
        ("https://a.com/p?igsh=1&igshid=2&gclid=3#f", "https://a.com/p#f"),
        ("https://a.com/p?q=a+b&&x", "https://a.com/p?q=a+b&&x"),
    ],
)
def test_tracking_parameters_are_dropped(url: str, address: str) -> None:
    assert canonical_address(url) == address


def test_not_a_naver_post() -> None:
    for url in [
        "https://blog.naver.com.evil.example/a/1",
        "https://blog.naver.com/PostList.naver?blogId=a",
        "https://blog.naver.com/a/b",
        "https://blog.naver.com/a.xml/1",
        "https://[",
    ]:
        assert blog_post(url) is None


def test_a_direct_save_and_a_post_are_the_same_article(world: World) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    post = item(world, feed(world, 1), "Post")
    link = f"{POST}?fromRss=true&trackingCode=rss"
    world.sql("UPDATE items SET url = ? WHERE id = ?", link, post)
    saved = read_saved(world, web, client, POST)["id"]

    listed = {entry["id"]: entry for entry in get(client, filter="all")["items"]}

    assert (listed[post]["saved_id"], listed[post]["direct"]) == (saved, True)
    assert client.post(f"/api/items/{post}/save").json()["saved_id"] == saved


def test_a_copy_stored_under_the_old_key_is_still_found(world: World) -> None:
    client = world.client(fetch=Web().fetch)
    post = item(world, feed(world, 1), "Post")
    link = "https://a.com/p?utm_source=rss"
    world.sql("UPDATE items SET url = ? WHERE id = ?", link, post)
    ((copy,),) = world.sql(
        "INSERT INTO items (owner_id, dedupe_key, url, source_item_id) "
        "VALUES (1, ?, ?, ?) RETURNING id",
        saved_key(link),
        link,
        post,
    )

    assert client.post(f"/api/items/{post}/save").json()["saved_id"] == copy
    # Added by hand, it becomes a link, which the post cannot remove.
    assert save(client, "https://a.com/p").json()["id"] == copy
    assert code_of(client.delete(f"/api/items/{post}/save")) == (409, "saved_directly")


def read(client, item_id: int):  # pyright: ignore
    return client.post(f"/api/items/{item_id}/page")  # pyright: ignore


def test_the_relay_refuses_a_naver_link_but_not_a_post(world: World) -> None:
    web = Web()
    web.bodies[POST] = b"<html>post</html>"
    client = world.client(fetch=web.fetch)
    post = item(world, feed(world, 1), "Post")
    world.sql("UPDATE items SET url = ? WHERE id = ?", POST, post)
    other = "https://blog.naver.com/someone/2"
    link = read_saved(world, web, client, other)["id"]
    web.requested.clear()

    assert code_of(read(client, link)) == (422, "not_readable")
    assert web.requested == []
    assert world.sql(
        "SELECT count(*) FROM rate_events WHERE kind = 'reader_fetch'"
    ) == [(0,)]

    assert read(client, post).content == b"<html>post</html>"
    copy = world.sql(
        "INSERT INTO items (owner_id, dedupe_key, url, source_item_id) "
        "VALUES (1, 'copy', ?, ?) RETURNING id",
        POST,
        post,
    )[0][0]
    assert read(client, copy).status_code == 200  # pyright: ignore


def test_the_relay_of_a_link_stops_before_a_naver_page(world: World) -> None:
    web = Web()
    web.bodies["https://example.com/post"] = b"<title>t</title>"
    client = world.client(fetch=web.fetch)
    link = read_saved(world, web, client)["id"]
    web.redirects = {"https://example.com/post": POST}
    web.requested.clear()

    assert code_of(read(client, link)) == (422, "not_readable")
    assert web.requested == ["https://example.com/post"]


def head_of(parts: list[bytes], head_only: bool = True) -> tuple[bytes, int]:
    read = 0

    async def chunks() -> AsyncIterator[bytes]:
        nonlocal read
        for part in parts:
            read += 1
            yield part

    @asynccontextmanager
    async def request(href: str) -> AsyncGenerator[Response]:
        yield Response(200, None, chunks())

    def parse(url: str, base: str | None) -> Url:
        return parse_url(url, base)

    page = asyncio.run(
        fetch_capped("https://a.com/", parse, request, head_only=head_only)
    )
    return page.body, read


def test_a_long_page_is_read_to_the_end_of_its_head() -> None:
    parts = [b"<head><title>t</title></he", b"ad>\n<body>", b"x" * MAX_BYTES]

    assert head_of(parts) == (parts[0] + parts[1], 2)
    with pytest.raises(FeedError, match="too_large"):
        head_of(parts, head_only=False)


def test_a_head_without_an_end_is_cut_at_the_limit() -> None:
    body, read = head_of([b"x" * 600_000] * 5)

    assert (len(body), read) == (MAX_BYTES, 2)


def test_a_head_tag_inside_a_script_does_not_end_it() -> None:
    parts = [b"<head><script>'</head>'</script>", b"<title>t</title>"]

    assert head_of(parts)[0] == b"".join(parts)


@pytest.mark.parametrize("found", [True, False])
def test_a_short_link_to_a_bookmarked_post_takes_its_place(
    world: World, found: bool
) -> None:
    web = Web()
    web.redirects = {SHORT: POST}
    if not found:
        web.bodies = {}
    client = world.client(fetch=web.fetch)
    connect_discord(world)
    post = item(world, feed(world, 1), "Post")
    world.sql("UPDATE items SET url = ?, summary = 's' WHERE id = ?", POST, post)
    client.post(f"/api/items/{post}/save")
    sent(world)

    link = save(client, SHORT).json()["id"]
    assert process(world, web.fetch) == " links=1"

    # One row, with what the feed does not give taken from the bookmark.
    assert world.sql(
        "SELECT id, url, title, summary, is_link FROM items WHERE owner_id = 1"
    ) == [
        (link, POST, "글 제목", "첫 문장 & 둘째", 1)
        if found
        else (link, POST, "Post", "s", 1)
    ]
    assert get(client, filter="saved")["items"] == []
    (listed,) = get(client, filter="links")["items"]
    assert (listed["read"], listed["pending"]) == (False, False)
    # As when the address itself is added: nothing is sent.
    assert sent(world) == []
    (shown,) = get(client, filter="all")["items"]
    assert (shown["saved_id"], shown["direct"], shown["link"]) == (link, True, True)
    assert code_of(save(client, SHORT)) == (409, "already_saved")
    assert code_of(save(client, POST)) == (409, "already_saved")
