import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_feeds_api import World, code_of
from test_items_api import feed, get, ids, item, read, read_all

from adapters.delivery import deliver_due
from adapters.http import parse_url
from adapters.services import Reply
from adapters.webhook_crypto import encrypt
from api.deps import Context
from core.feed import FeedError
from core.fetch import Page
from core.saved import MAX_SAVED, SAVES_PER_HOUR, page_info, saved_key

URL = "https://example.com/post"
KEY = bytes(32)
WEBHOOK = "https://discord.com/api/webhooks/1/" + "t" * 30


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path / "app.db")
    world.pages[URL] = b"<html><head><title>\n A &amp; B </title></head></html>"
    yield world


def save(client: TestClient, url: str = URL):
    return client.post("/api/items", json={"url": url})


def connect_discord(world: World, user: int = 1) -> None:
    world.sql(
        "UPDATE users SET webhook_status = 'ok', webhook_enc = ? WHERE id = ?",
        encrypt(KEY, user, WEBHOOK),
        user,
    )


def sent(world: World) -> list[dict[str, Any]]:
    bodies: list[dict[str, Any]] = []

    async def send(url: str, body: bytes) -> Reply:
        bodies.append(json.loads(body))
        return Reply(204, b"")

    asyncio.run(
        deliver_due(world.settings.database_path, KEY, send, lambda: world.time)
    )
    return bodies


def add_saved(world: World, count: int, user: int = 1) -> None:
    for n in range(count):
        world.sql(
            "INSERT INTO items (owner_id, dedupe_key, url) VALUES (?, ?, 'x')",
            user,
            f"filler{n}",
        )


def test_saves_an_address_with_its_title_and_sends_it_once(world: World) -> None:
    client = world.client()
    connect_discord(world)

    response = save(client, "HTTPS://Example.com:443/post")

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["url"], body["title"], body["feed_id"]) == (URL, "A & B", None)
    assert (body["saved_id"], body["direct"]) == (body["id"], True)
    assert body["link"] is True
    assert get(client, filter="links")["items"] == [body]
    assert get(client)["items"] == []
    (message,) = sent(world)
    assert message["embeds"][0] == {"title": "A & B", "url": URL}
    assert message["allowed_mentions"] == {"parse": []}
    assert sent(world) == []
    assert code_of(save(client)) == (409, "already_saved")
    assert world.fetched == [URL]


def test_nothing_is_queued_without_a_webhook(world: World) -> None:
    client = world.client()

    assert save(client).status_code == 201

    assert world.sql("SELECT count(*) FROM deliveries") == [(0,)]


@pytest.mark.parametrize(
    "page",
    [FeedError("timeout"), FeedError("too_large"), OSError(), b"%PDF-1.7", b""],
)
def test_the_address_is_the_title_when_there_is_none(
    world: World, page: bytes | Exception
) -> None:
    world.pages[URL] = page

    assert save(world.client()).json()["title"] == URL


def test_the_fragment_is_kept_and_tells_addresses_apart(world: World) -> None:
    async def fetch(url: str, **_: object) -> Page:
        return Page(url.split("#")[0], b"<title>t</title>")

    client = world.client(fetch=fetch)

    assert save(client, f"{URL}#one").json()["url"] == f"{URL}#one"
    assert save(client, f"{URL}#two").status_code == 201


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/a",
        "http://127.0.0.1/",
        "http://localhost/",
        "http://u:p@example.com/",
        "http://example.com:8080/",
        "https://app.example/x",
        "not a url",
    ],
)
def test_rejects_forbidden_addresses_before_any_request(world: World, url: str) -> None:
    assert code_of(save(world.client(), url)) == (400, "blocked_url")
    assert world.fetched == []
    assert world.sql("SELECT count(*) FROM rate_events") == [(0,)]


def test_a_forbidden_target_found_while_fetching_stores_nothing(world: World) -> None:
    # A private address behind the name, or a redirect to one.
    world.pages[URL] = FeedError("blocked_url")

    assert code_of(save(world.client())) == (400, "blocked_url")

    assert world.sql("SELECT count(*) FROM items") == [(0,)]


def test_the_default_fetch_is_the_guarded_one(world: World) -> None:
    from api.app import create_app

    app = create_app(replace(world.settings))
    fetch = app.state.context.fetch

    assert fetch.func.__name__ == "fetch_page"
    assert fetch.keywords == {"service_domain": "app.example"}


def test_hourly_limit(world: World) -> None:
    client = world.client()
    for n in range(SAVES_PER_HOUR):
        assert save(client, f"https://example.com/{n}").status_code == 201

    assert code_of(save(client)) == (429, "rate_limited")
    # Removing one does not give an attempt back.
    client.delete(f"/api/items/{ids(get(client, filter='links'))[0]}")
    assert code_of(save(client)) == (429, "rate_limited")
    world.time += 3601
    assert save(client).status_code == 201


def test_total_limit_counts_copies_and_urls(world: World) -> None:
    client = world.client()
    post = item(world, feed(world, 1))
    add_saved(world, MAX_SAVED)

    assert code_of(save(client)) == (409, "save_limit")
    assert code_of(client.post(f"/api/items/{post}/save")) == (409, "save_limit")
    assert world.fetched == []


def test_one_fetch_at_a_time_per_user(world: World) -> None:
    client = world.client()
    assert isinstance(client.app, FastAPI)
    context: Context = client.app.state.context
    context.saving.add(1)

    assert code_of(save(client)) == (429, "save_busy")

    context.saving.clear()
    world.pages[URL] = RuntimeError()
    assert save(client).status_code == 201
    assert context.saving == set()


def test_saving_a_post_copies_it_without_request_or_delivery(world: World) -> None:
    client = world.client()
    connect_discord(world)
    source = feed(world, 1)
    post = item(world, source, "Post", published=5)
    world.sql("UPDATE items SET url = ?, summary = 's' WHERE id = ?", URL, post)
    assert read(client, post).status_code == 200

    response = client.post(f"/api/items/{post}/save")

    assert response.status_code == 200, response.text
    copy = response.json()["saved_id"]
    assert response.json()["direct"] is False
    assert client.post(f"/api/items/{post}/save").json()["saved_id"] == copy
    assert (world.fetched, sent(world)) == ([], [])
    # The copy is hidden behind its original, which says that it is saved.
    (listed,) = get(client, filter="all")["items"]
    assert (listed["id"], listed["saved_id"], listed["direct"]) == (post, copy, False)
    (kept,) = get(client, filter="saved")["items"]
    assert (kept["id"], kept["title"], kept["summary"], kept["read"]) == (
        copy,
        "Post",
        "s",
        True,
    )

    assert client.delete(f"/api/items/{post}/save").status_code == 200
    assert client.delete(f"/api/items/{post}/save").status_code == 200
    assert get(client, filter="saved")["items"] == []


def test_read_changes_apply_to_post_and_copy(world: World) -> None:
    client = world.client()
    source = feed(world, 1)
    post = item(world, source, created=world.time)
    copy = client.post(f"/api/items/{post}/save").json()["saved_id"]

    def states() -> list[tuple[object, ...]]:
        return world.sql("SELECT item_id FROM item_states ORDER BY item_id")

    assert get(client)["unread"] == 1
    assert get(client, filter="saved")["unread"] == 1
    for target in (post, copy):
        assert read(client, target).status_code == 200
        assert states() == [(post,), (copy,)]
        assert read(client, target, False).status_code == 200
        assert states() == []
    for body in ({"filter": "all"}, {"filter": "saved"}, {"feed_id": source}):
        assert read_all(client, world.time, **body).status_code == 200
        assert states() == [(post,), (copy,)]
        world.sql("DELETE FROM item_states")


def test_read_all_of_saved_leaves_other_posts(world: World) -> None:
    client = world.client()
    item(world, feed(world, 1), created=world.time)
    save(client)

    assert read_all(client, world.time, filter="saved").status_code == 200

    assert get(client)["unread"] == 1


def test_saved_items_survive_unsubscribing(world: World) -> None:
    client = world.client()
    source = feed(world, 1)
    post = item(world, source, "Post")
    copy = client.post(f"/api/items/{post}/save").json()["saved_id"]
    direct = save(client).json()["id"]

    assert client.delete(f"/api/feeds/{source}").status_code == 200

    assert ids(get(client)) == [copy]
    assert ids(get(client, filter="saved")) == [copy]
    assert ids(get(client, filter="links")) == [direct]


def test_a_copy_shows_when_its_original_is_emptied(world: World) -> None:
    client = world.client()
    post = item(world, feed(world, 1), "Post")
    copy = client.post(f"/api/items/{post}/save").json()["saved_id"]

    world.sql("UPDATE items SET url = '', title = '' WHERE id = ?", post)

    assert ids(get(client)) == [copy]
    assert get(client)["unread"] == 1


def test_a_post_of_a_directly_saved_address(world: World) -> None:
    client = world.client()
    post = item(world, feed(world, 1), "Post", published=1)
    world.sql("UPDATE items SET url = ? WHERE id = ?", URL, post)
    direct = save(client).json()["id"]

    (listed,) = get(client)["items"]
    assert (listed["saved_id"], listed["direct"], listed["link"]) == (
        direct,
        True,
        True,
    )
    assert code_of(client.delete(f"/api/items/{post}/save")) == (409, "saved_directly")
    assert client.delete(f"/api/items/{direct}").status_code == 200


def test_delete_removes_state_and_delivery(world: World) -> None:
    client = world.client()
    connect_discord(world)
    saved = save(client).json()["id"]
    read(client, saved)

    assert client.delete(f"/api/items/{saved}").status_code == 200

    assert world.sql("SELECT count(*) FROM item_states") == [(0,)]
    assert sent(world) == []
    assert code_of(client.delete(f"/api/items/{saved}")) == (404, "not_found")


def test_other_users_saved_items_and_posts_are_out_of_reach(world: World) -> None:
    client, other = world.client(), world.client(2)
    post = item(world, feed(world, 2))
    theirs = save(other).json()["id"]

    assert get(client, filter="saved")["items"] == []
    assert get(client)["has_saved"] is False
    assert code_of(client.delete(f"/api/items/{theirs}")) == (404, "not_found")
    assert code_of(read(client, theirs)) == (404, "not_found")
    assert code_of(client.post(f"/api/items/{post}/save")) == (404, "not_found")
    assert code_of(client.post(f"/api/items/{theirs}/save")) == (404, "not_found")
    assert code_of(client.delete(f"/api/items/{post}/save")) == (404, "not_found")
    # A feed's post cannot be deleted, even by its subscriber.
    assert code_of(other.delete(f"/api/items/{post}")) == (404, "not_found")
    # The same address is saved by each on their own.
    assert save(client).status_code == 201


def test_pages_through_posts_and_saved_items(world: World) -> None:
    client = world.client()
    source = feed(world, 1)
    for n in range(40):
        item(world, source, published=n)
    add_saved(world, 40)

    body = get(client, filter="all")
    seen = ids(body)
    while body["next_cursor"]:
        body = get(client, filter="all", cursor=body["next_cursor"])
        seen += ids(body)

    assert len(seen) == len(set(seen)) == 80
    assert len(ids(get(client, feed_id=source))) == 30


@pytest.mark.parametrize(
    ("data", "title"),
    [
        (b"<title>a  <b>\n</title>", "a <b>"),
        ("<meta charset=euc-kr><title>한글</title>".encode("cp949"), "한글"),
        ("<title>한글</title>".encode("cp949"), ""),
        (b'<meta charset="punycode"><title>t</title>', "t"),
        (b"<svg><title>icon</title></svg><title>page</title>", "page"),
        (b"<script>'<title>no</title>'</script>", ""),
        (b"<title>" + b"x" * 1000, "x" * 500),
        (b"<html></html>", ""),
    ],
)
def test_page_title(data: bytes, title: str) -> None:
    assert page_info(data)[0] == title


def test_an_overlong_host_is_refused_before_encoding() -> None:
    with pytest.raises(ValueError, match="forbidden host"):
        parse_url(f"https://{'a' * 254}.com/", None)


def test_notify_false_queues_nothing(world: World) -> None:
    client = world.client()
    connect_discord(world)

    response = client.post("/api/items", json={"url": URL, "notify": False})

    assert response.status_code == 201, response.text
    assert world.sql("SELECT count(*) FROM deliveries") == [(0,)]
    assert sent(world) == []


@pytest.mark.parametrize("notify", ["false", 0, None])
def test_notify_must_be_a_boolean(world: World, notify: object) -> None:
    response = world.client().post("/api/items", json={"url": URL, "notify": notify})

    assert code_of(response) == (400, "invalid_request")


def test_a_saved_address_answers_with_its_item(world: World) -> None:
    client = world.client()
    saved = save(client).json()["id"]

    response = save(client, "HTTPS://Example.com:443/post")

    assert response.status_code == 409
    assert response.json() == {"error": "already_saved", "id": saved, "url": URL}


@pytest.mark.parametrize("notify", [True, False])
def test_adding_a_bookmarked_address_makes_its_copy_a_link(
    world: World, notify: bool
) -> None:
    client = world.client()
    connect_discord(world)
    post = item(world, feed(world, 1), "Post", published=5)
    stored = "HTTPS://Example.com:443/post"
    world.sql("UPDATE items SET url = ?, summary = 's' WHERE id = ?", stored, post)
    copy = client.post(f"/api/items/{post}/save").json()["saved_id"]
    assert read(client, post).status_code == 200

    response = client.post("/api/items", json={"url": URL, "notify": notify})

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["id"], body["url"], body["title"], body["summary"]) == (
        copy,
        stored,
        "Post",
        "s",
    )
    assert (body["direct"], body["link"], body["read"]) == (True, True, True)
    assert get(client, filter="links")["items"] == [body]
    assert get(client, filter="saved")["items"] == []
    # Nothing is fetched, sent or counted.
    assert (world.fetched, sent(world)) == ([], [])
    assert world.sql("SELECT count(*) FROM rate_events") == [(0,)]
    # The post shows it as saved, and only the link's deletion removes it.
    (listed,) = get(client, filter="all")["items"]
    assert (listed["saved_id"], listed["direct"], listed["link"]) == (copy, True, True)
    assert code_of(client.delete(f"/api/items/{post}/save")) == (409, "saved_directly")
    assert code_of(save(client)) == (409, "already_saved")


def test_another_users_bookmark_is_not_taken(world: World) -> None:
    client = world.client(2)
    post = item(world, feed(world, 2), "Post")
    world.sql("UPDATE items SET url = ? WHERE id = ?", URL, post)
    copy = client.post(f"/api/items/{post}/save").json()["saved_id"]

    assert save(world.client()).json()["id"] != copy
    assert world.sql("SELECT is_link FROM items WHERE id = ?", copy) == [(0,)]


def test_the_addition_answers_with_the_item_saved_meanwhile(world: World) -> None:
    async def fetch(url: str, **_: object) -> Page:
        world.sql(
            "INSERT INTO items (id, owner_id, dedupe_key, url, is_link) "
            "VALUES (70, 1, ?, ?, 1)",
            saved_key(url),
            url,
        )
        return Page(url, b"")

    response = save(world.client(fetch=fetch))

    assert response.json() == {"error": "already_saved", "id": 70, "url": URL}


def test_another_users_item_is_not_named(world: World) -> None:
    assert save(world.client(2)).status_code == 201

    assert save(world.client()).status_code == 201
