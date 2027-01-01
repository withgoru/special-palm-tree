from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_feeds_api import World, code_of

from adapters.db import connect
from adapters.item_store import PAGE_SIZE, page


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def feed(world: World, *users: int, title: str | None = None) -> int:
    ((feed_id,),) = world.sql(
        "INSERT INTO feeds (url, title) VALUES "
        "('https://e.example/' || (SELECT count(*) FROM feeds), ?) RETURNING id",
        title,
    )
    assert isinstance(feed_id, int)
    for user in users:
        world.sql(
            "INSERT INTO subscriptions (user_id, feed_id) VALUES (?, ?)", user, feed_id
        )
    return feed_id


def item(
    world: World,
    feed_id: int,
    title: str = "t",
    published: int | None = None,
    created: int = 100,
) -> int:
    ((item_id,),) = world.sql(
        "INSERT INTO items (feed_id, dedupe_key, title, published_at, created_at) "
        "VALUES (?, (SELECT count(*) FROM items), ?, ?, ?) RETURNING id",
        feed_id,
        title,
        published,
        created,
    )
    assert isinstance(item_id, int)
    return item_id


def get(client: TestClient, **params: str | int) -> dict[str, Any]:
    response = client.get("/api/items", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(body: dict[str, Any]) -> list[int]:
    return [entry["id"] for entry in body["items"]]


def read(client: TestClient, item_id: int, value: bool = True):
    return client.patch(f"/api/items/{item_id}", json={"read": value})


def read_all(client: TestClient, before: int, **body: str | int):
    return client.post(
        "/api/items/read-all", json={"filter": "unread", "before": before, **body}
    )


def test_lists_newest_first_without_empty_rows(world: World) -> None:
    client = world.client()
    named, unnamed = feed(world, 1, title="Named"), feed(world, 1)
    old = item(world, named, "old", published=10)
    stored = item(world, unnamed, "undated", created=50)
    new = item(world, named, "new", published=60)
    item(world, named, "")

    body = get(client)

    assert ids(body) == [new, stored, old]
    assert body["items"][1] == {
        "id": stored,
        "feed_id": unnamed,
        "source": "https://e.example/1",
        "url": "",
        "title": "undated",
        "summary": "",
        "time": 50,
        "read": False,
        "saved_id": None,
        "direct": False,
        "link": False,
        "pending": False,
        "memo": "",
        "remind_on": None,
        "remind_status": None,
    }
    assert body["items"][0]["source"] == "Named"
    assert (body["next_cursor"], body["time"], body["unread"]) == (None, world.time, 3)
    assert ids(get(client, feed_id=unnamed)) == [stored]


def test_two_users_never_see_or_change_each_others_items(world: World) -> None:
    client, other = world.client(), world.client(2)
    shared, private = feed(world, 1, 2), feed(world, 2)
    both = item(world, shared, published=1)
    theirs = item(world, private, published=2)

    assert ids(get(client, filter="all")) == [both]
    assert get(client)["unread"] == 1
    assert code_of(client.get(f"/api/items?feed_id={private}")) == (404, "not_found")
    assert code_of(read(client, theirs)) == (404, "not_found")
    assert code_of(read_all(client, world.time, feed_id=private)) == (404, "not_found")
    assert world.sql("SELECT count(*) FROM item_states") == [(0,)]

    # A shared post is read for one of them only.
    assert read(client, both).status_code == 200
    assert read_all(client, world.time).status_code == 200
    assert ids(get(client)) == []
    assert ids(get(other)) == [theirs, both]
    assert world.sql("SELECT user_id, item_id FROM item_states") == [(1, both)]
    assert read(other, both, False).status_code == 200
    assert get(client, filter="all")["items"][0]["read"] is True


def test_read_and_unread(world: World) -> None:
    client = world.client()
    first = item(world, feed(world, 1), published=1)

    assert read(client, first).status_code == 200
    world.time += 10
    assert read(client, first).status_code == 200
    # The first reading is kept.
    assert world.sql("SELECT read_at FROM item_states") == [(world.time - 10,)]
    assert get(client) | {"items": []} == {
        "items": [],
        "next_cursor": None,
        "time": world.time,
        "unread": 0,
        "has_saved": False,
    }
    assert get(client, filter="all")["items"][0]["read"] is True

    assert read(client, first, False).status_code == 200
    assert ids(get(client)) == [first]


def test_read_all_stops_at_the_time_of_the_first_page(world: World) -> None:
    client = world.client()
    chosen, rest = feed(world, 1), feed(world, 1)
    seen = item(world, chosen, created=world.time)
    elsewhere = item(world, rest, created=world.time)
    before = get(client)["time"]
    # Collected afterwards, even though it was published long ago.
    world.time += 60
    later = item(world, chosen, published=1, created=world.time)

    assert read_all(client, before, feed_id=chosen).status_code == 200
    assert ids(get(client)) == [elsewhere, later]
    assert read_all(client, before).status_code == 200
    assert ids(get(client)) == [later]
    states = world.sql("SELECT item_id FROM item_states ORDER BY item_id")
    assert states == [(seen,), (elsewhere,)]


def test_read_all_limits_a_future_time_to_now(world: World) -> None:
    client = world.client()
    item(world, feed(world, 1), created=world.time + 1)

    assert read_all(client, 2**62).status_code == 200

    assert get(client)["unread"] == 1


@pytest.mark.parametrize("filter_", ["unread", "all"])
def test_pages_through_equal_times_across_feeds(world: World, filter_: str) -> None:
    client = world.client()
    feeds = [feed(world, 1) for _ in range(3)]
    expected = [
        item(world, feeds[n % 3], published=n // 7) for n in range(PAGE_SIZE * 2 + 5)
    ][::-1]

    body = get(client, filter=filter_)
    seen = ids(body)
    assert len(seen) == PAGE_SIZE
    # Reading what was shown does not shift the following pages.
    for item_id in seen[:3]:
        read(client, item_id)
    while body["next_cursor"]:
        body = get(client, filter=filter_, cursor=body["next_cursor"])
        assert body["unread"] is None
        seen += ids(body)

    assert seen == expected


def test_a_full_last_page_has_no_cursor(world: World) -> None:
    client = world.client()
    feed_id = feed(world, 1)
    for n in range(PAGE_SIZE):
        item(world, feed_id, published=n)

    assert get(client)["next_cursor"] is None


def test_needs_a_session_and_own_origin(world: World) -> None:
    client = world.client()
    first = item(world, feed(world, 1))
    evil = client.patch(
        f"/api/items/{first}",
        json={"read": True},
        headers={"Origin": "https://evil.example"},
    )
    assert code_of(evil) == (403, "forbidden_origin")
    client.cookies.clear()

    assert code_of(client.get("/api/items")) == (401, "unauthorized")
    assert code_of(read(client, first)) == (401, "unauthorized")
    assert code_of(read_all(client, 1)) == (401, "unauthorized")
    assert world.sql("SELECT count(*) FROM item_states") == [(0,)]


@pytest.mark.parametrize(
    "query",
    [
        "filter=x",
        "feed_id=0",
        f"feed_id={2**64}",
        "cursor=1",
        "cursor=a.b",
        f"cursor=1.{2**63}",
        "cursor=" + "1" * 50,
    ],
)
def test_rejects_bad_queries(world: World, query: str) -> None:
    response = world.client().get(f"/api/items?{query}")

    assert code_of(response) == (400, "invalid_request")


def test_rejects_bad_bodies(world: World) -> None:
    client = world.client()

    for response in (
        client.patch("/api/items/1", json={"read": "yes"}),
        client.patch(f"/api/items/{2**64}", json={"read": True}),
        read_all(client, -1),
        read_all(client, 1, filter="x"),
        client.post("/api/items/read-all", json={"filter": "all"}),
    ):
        assert code_of(response) == (400, "invalid_request")


def test_each_feed_is_read_through_the_time_index(world: World) -> None:
    world.client()
    statements: list[str] = []
    with closing(connect(world.settings.database_path)) as con:
        con.set_trace_callback(statements.append)
        page(con, 1, "unread", None, (5, 5))
        posts, saved = statements
        plan = con.execute(f"EXPLAIN QUERY PLAN {posts}").fetchall()
        saved_plan = str(con.execute(f"EXPLAIN QUERY PLAN {saved}").fetchall())

    details = " / ".join(str(row[3]) for row in plan)
    assert "items_feed_time (feed_id=? AND <expr><?)" in details, details
    assert "SCAN" not in details, details
    assert "items_saved_time (owner_id=? AND <expr><?)" in saved_plan, saved_plan


def test_the_link_list_holds_own_links_only(world: World) -> None:
    client = world.client()
    mine = feed(world, 1)
    post = item(world, mine, "post")
    insert = (
        "INSERT INTO items (owner_id, dedupe_key, title, created_at, is_link) "
        "VALUES (?, ?, ?, 100, ?) RETURNING id"
    )
    ((link,),) = world.sql(insert, 1, "a", "link", 1)
    ((bookmark,),) = world.sql(insert, 1, "b", "bookmark", 0)
    world.client(2)
    world.sql(insert, 2, "c", "theirs", 1)

    body = get(client, filter="links")

    assert ids(body) == [link]
    assert body["unread"] == 1
    # No other view holds a link, nor counts it.
    for view in ("unread", "all"):
        assert set(ids(get(client, filter=view))) == {post, bookmark}
        assert get(client, filter=view)["unread"] == 2
    assert ids(get(client, filter="saved")) == [bookmark]
    assert get(client, filter="saved")["unread"] == 1

    assert read_all(client, 100, filter="links").status_code == 200

    assert get(client, filter="links")["unread"] == 0
    assert ids(get(client, filter="links", unread="true")) == []
    assert ids(get(client, filter="links")) == [link]
    assert set(ids(get(client, filter="unread"))) == {post, bookmark}


def test_a_saved_address_is_a_link_and_a_saved_post_is_not(world: World) -> None:
    client = world.client()
    post = item(world, feed(world, 1), "post")

    assert client.post("/api/items", json={"url": "https://e.example/a"}).is_success
    assert client.post(f"/api/items/{post}/save").is_success

    assert [entry["url"] for entry in get(client, filter="links")["items"]] == [
        "https://e.example/a"
    ]


def test_the_link_list_ignores_a_feed(world: World) -> None:
    client = world.client()

    assert get(client, filter="links", feed_id=999)["items"] == []
    assert read_all(client, 100, filter="links", feed_id=999).status_code == 200


def test_links_are_apart_from_read_all_and_has_saved(world: World) -> None:
    client = world.client()
    post = item(world, feed(world, 1), "post")

    assert client.post("/api/items", json={"url": "https://e.example/a"}).is_success
    assert get(client)["has_saved"] is False
    for view in ("unread", "saved"):
        assert read_all(client, world.time, filter=view).status_code == 200

    assert get(client, filter="links")["unread"] == 1
    assert get(client, filter="all")["items"][0]["id"] == post


def test_pages_through_unread_links(world: World) -> None:
    client = world.client()
    for n in range(PAGE_SIZE * 2 + 1):
        world.sql(
            "INSERT INTO items (owner_id, dedupe_key, title, created_at, is_link) "
            "VALUES (1, ?, 't', ?, 1)",
            str(n),
            n,
        )
    read(client, ids(get(client, filter="links"))[0])

    body = get(client, filter="links", unread="true")
    seen = ids(body)
    while body["next_cursor"]:
        cursor = body["next_cursor"]
        body = get(client, filter="links", unread="true", cursor=cursor)
        seen += ids(body)

    assert len(seen) == len(set(seen)) == PAGE_SIZE * 2
