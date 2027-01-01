import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import httpcore
import pytest
from fastapi.testclient import TestClient
from test_feeds_api import World, code_of
from test_items_api import feed, item

from core.auth import DAY
from core.feed import FeedError
from core.fetch import Page
from core.reader import (
    READS_PER_DAY,
    READS_PER_DAY_TOTAL,
    READS_PER_HOUR,
    is_html,
    relay_type,
)

URL = "https://news.example/secret-address"
BODY = b"<!doctype html><title>t</title><p>secret words</p>"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


class Web:
    def __init__(self) -> None:
        self.answer: Page | Exception = Page(URL, BODY, content_type="text/html")
        self.fetched: list[str] = []

    async def fetch(self, url: str, **_: object) -> Page:
        self.fetched.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def post_of(world: World, *users: int, url: str = URL) -> int:
    item_id = item(world, feed(world, *users))
    world.sql("UPDATE items SET url = ? WHERE id = ?", url, item_id)
    return item_id


def saved_of(world: World, user: int, url: str = URL) -> int:
    ((item_id,),) = world.sql(
        "INSERT INTO items (owner_id, dedupe_key, url, title) "
        "VALUES (?, 'k' || (SELECT count(*) FROM items), ?, 't') RETURNING id",
        user,
        url,
    )
    assert isinstance(item_id, int)
    return item_id


def read(client: TestClient, item_id: int):
    return client.post(f"/api/items/{item_id}/page")


def counted(world: World) -> object:
    return world.sql("SELECT count(*) FROM rate_events WHERE kind = 'reader_fetch'")[0][
        0
    ]


def used(world: World, user: int, count: int, age: int) -> None:
    for _ in range(count):
        world.sql(
            "INSERT INTO rate_events (user_id, kind, created_at) "
            "VALUES (?, 'reader_fetch', ?)",
            user,
            world.time - age,
        )


@pytest.mark.parametrize("own", [post_of, saved_of])
def test_passes_the_page_of_an_own_item_on(
    world: World, own: Callable[[World, int], int]
) -> None:
    web = Web()
    web.answer = Page(URL, BODY, content_type="Text/HTML; Charset=EUC-KR")
    client = world.client(fetch=web.fetch)

    response = read(client, own(world, 1))

    assert response.status_code == 200
    assert response.content == BODY
    assert response.headers["content-type"] == "text/plain; charset=EUC-KR"
    assert response.headers["content-disposition"] == "attachment"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert web.fetched == [URL]
    assert counted(world) == 1


def test_other_items_are_not_found_and_not_counted(world: World) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    world.client(2)
    theirs = [post_of(world, 2), saved_of(world, 2)]
    blanked = [post_of(world, 1, url=""), saved_of(world, 1, url="")]

    for item_id in [*theirs, *blanked, 999]:
        assert code_of(read(client, item_id)) == (404, "not_found")

    assert web.fetched == []
    assert counted(world) == 0


def test_needs_a_session_the_own_origin_and_post(world: World) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    item_id = post_of(world, 1)
    path = f"/api/items/{item_id}/page"

    assert client.get(path).status_code == 405
    foreign = client.post(path, headers={"Origin": "https://evil.example"})
    assert code_of(foreign) == (403, "forbidden_origin")
    client.cookies.clear()
    assert code_of(client.post(path)) == (401, "unauthorized")
    assert web.fetched == []


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (Page(URL, b"%PDF-1.7", content_type="application/pdf"), 422, "not_html"),
        (Page(URL, b"%PDF-1.7"), 422, "not_html"),
        (FeedError("too_large"), 422, "too_large"),
        (FeedError("http_403"), 422, "http_403"),
        (FeedError("blocked_url"), 400, "blocked_url"),
        (httpcore.ConnectError(URL), 422, "network"),
        (RuntimeError(URL), 422, "failed"),
    ],
)
def test_failures(
    world: World,
    caplog: pytest.LogCaptureFixture,
    answer: Page | Exception,
    status: int,
    code: str,
) -> None:
    web = Web()
    web.answer = answer
    client = world.client(fetch=web.fetch)
    item_id = post_of(world, 1)

    with caplog.at_level(logging.DEBUG):
        response = read(client, item_id)
        # The slot was given back.
        assert code_of(read(client, item_id)) == (status, code)

    assert code_of(response) == (status, code)
    logged = [r.getMessage() for r in caplog.records if r.name != "httpx2"]
    assert not any("secret" in message for message in logged)


@pytest.mark.parametrize("content_type", ["application/xhtml+xml", None])
def test_accepts_xhtml_and_html_without_a_header(
    world: World, content_type: str | None
) -> None:
    web = Web()
    web.answer = Page(URL, BODY, content_type=content_type)
    client = world.client(fetch=web.fetch)

    response = read(client, post_of(world, 1))

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain"


@pytest.mark.parametrize(
    ("count", "age"), [(READS_PER_HOUR, 10), (READS_PER_DAY, 2 * 3600)]
)
def test_limits_of_one_user(world: World, count: int, age: int) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    item_id = post_of(world, 1)
    used(world, 1, count - 1, age)

    assert read(client, item_id).status_code == 200
    world.sql("UPDATE rate_events SET created_at = ?", world.time - age)
    assert code_of(read(client, item_id)) == (429, "rate_limited")
    assert len(web.fetched) == 1
    assert counted(world) == count

    world.time += DAY
    assert read(client, item_id).status_code == 200


def test_limit_of_all_users(world: World) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    world.client(2)
    item_id = post_of(world, 1)
    used(world, 2, READS_PER_DAY_TOTAL - 1, 2 * 3600)

    assert read(client, item_id).status_code == 200
    assert code_of(read(client, item_id)) == (429, "rate_limited")
    assert len(web.fetched) == 1


@pytest.mark.parametrize("busy", [{1}, {2, 3, 4, 5}])
def test_only_so_many_at_once(world: World, busy: set[int]) -> None:
    web = Web()
    client = world.client(fetch=web.fetch)
    item_id = post_of(world, 1)
    client.app.state.context.reading.update(busy)  # pyright: ignore

    assert code_of(read(client, item_id)) == (429, "reader_busy")
    assert web.fetched == []
    assert counted(world) == 0


def test_content_types() -> None:
    assert relay_type('text/html; charset="utf-8"; x=1') == "text/plain; charset=utf-8"
    for bad in [None, "text/html", "text/html; charset=a b", "x; charset=" + "a" * 41]:
        assert relay_type(bad) in ("text/plain", "text/plain; charset=a")
    assert relay_type("x; charset=" + "a" * 41) == "text/plain"
    assert relay_type('x; charset="a\r\nb"') == "text/plain"
    assert not is_html("", BODY)
    assert not is_html("text/plain", BODY)
