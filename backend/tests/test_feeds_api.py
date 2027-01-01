import asyncio
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adapters.config import Settings
from adapters.db import connect, migrate
from adapters.http import fetch_page
from api.app import create_app
from api.deps import SESSION_COOKIE
from core.auth import new_token, token_hash
from core.feed import FeedError
from core.fetch import LinkFetch, Page
from core.subscribe import ADDS_PER_DAY, MAX_FEEDS, MAX_FEEDS_PER_USER

ORIGIN = "https://app.example"
RSS = (
    b"<rss><channel><title>My feed</title>"
    b"<item><guid>1</guid><title>one</title></item></channel></rss>"
)
FEED = "https://example.com/feed"


def page_linking(href: str) -> bytes:
    return (
        "<!DOCTYPE html><html><head>"
        f'<link rel="alternate" type="application/rss+xml" href="{href}">'
        "</head></html>"
    ).encode()


class World:
    """A migrated database, a clock and a fake web."""

    def __init__(self, path: Path) -> None:
        self.time = 1_000_000
        self.fetched: list[str] = []
        self.pages: dict[str, bytes | Exception] = {FEED: RSS}
        # url -> the url it redirects to.
        self.redirects: dict[str, str] = {}
        self.settings = Settings(database_path=path, service_domain="app.example")
        # host -> what it resolves to; a public address if not named.
        self.addresses: dict[str, list[str]] = {}
        with closing(connect(path)) as con:
            migrate(con)

    async def fetch(self, url: str, **_: object) -> Page:
        self.fetched.append(url)
        url = self.redirects.get(url, url)
        body = self.pages.get(url, FeedError("http_404"))
        if isinstance(body, Exception):
            raise body
        return Page(url, body)

    async def resolve(self, host: str, port: int) -> list[str]:
        return self.addresses.get(host, ["93.184.215.14"])

    def sql(self, query: str, *values: object) -> list[tuple[object, ...]]:
        with closing(connect(self.settings.database_path)) as con:
            return con.execute(query, values).fetchall()

    def client(self, user: int = 1, fetch: LinkFetch | None = None) -> TestClient:
        token = new_token()
        self.sql(
            "INSERT OR IGNORE INTO users (id, email) VALUES (?, ?)",
            user,
            f"u{user}@example.com",
        )
        self.sql(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            token_hash(token),
            user,
            2**40,
        )
        app = create_app(
            replace(self.settings),
            now=lambda: self.time,
            fetch=fetch or self.fetch,
            resolve=self.resolve,
        )
        client = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        client.cookies.set(SESSION_COOKIE, token)
        return client

    def existing(self, count: int, subscriber: int | None = None) -> None:
        for n in range(count):
            url = f"https://example.org/{n}"
            ((feed_id,),) = self.sql(
                "INSERT INTO feeds (url) VALUES (?) RETURNING id", url
            )
            if subscriber is not None:
                self.sql(
                    "INSERT INTO subscriptions (user_id, feed_id) VALUES (?, ?)",
                    subscriber,
                    feed_id,
                )


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def add(client: TestClient, url: str = FEED):
    return client.post("/api/feeds", json={"url": url})


def code_of(response: object) -> tuple[int, str]:
    status: int = response.status_code  # pyright: ignore
    return status, response.json()["error"]  # pyright: ignore


def test_add_list_and_remove(world: World) -> None:
    client = world.client()

    response = add(client, "  https://EXAMPLE.com:443/feed#top ")

    assert response.status_code == 201
    feed = response.json()
    assert feed == {
        "id": feed["id"],
        "url": FEED,
        "title": "My feed",
        "status": "pending",
        "last_error": None,
        "last_success_at": None,
        "notify": True,
    }
    assert client.get("/api/feeds").json() == {"feeds": [feed]}
    assert code_of(add(client)) == (409, "already_subscribed")
    # A second subscriber shares the feed without a fetch.
    other = world.client(2)
    assert add(other).status_code == 201
    assert world.fetched == [FEED]

    assert client.delete(f"/api/feeds/{feed['id']}").status_code == 200
    assert world.sql("SELECT count(*) FROM feeds") == [(1,)]
    assert other.delete(f"/api/feeds/{feed['id']}").status_code == 200
    assert world.sql("SELECT count(*) FROM feeds") == [(0,)]


def test_unsubscribe_removes_own_states_and_keeps_saved_copies(world: World) -> None:
    client, other = world.client(), world.client(2)
    feed_id = add(client).json()["id"]
    add(other)
    ((item,),) = world.sql(
        "INSERT INTO items (feed_id, dedupe_key) VALUES (?, 'k') RETURNING id", feed_id
    )
    for user in (1, 2):
        world.sql("INSERT INTO item_states VALUES (?, ?, 1)", user, item)
        world.sql("INSERT INTO deliveries (user_id, item_id) VALUES (?, ?)", user, item)
    world.sql(
        "INSERT INTO items (owner_id, dedupe_key, source_item_id) VALUES (1, 's', ?)",
        item,
    )

    client.delete(f"/api/feeds/{feed_id}")

    assert world.sql("SELECT user_id FROM item_states") == [(2,)]
    assert world.sql("SELECT user_id FROM deliveries") == [(2,)]
    other.delete(f"/api/feeds/{feed_id}")
    assert world.sql("SELECT dedupe_key, source_item_id FROM items") == [("s", None)]


def test_other_users_get_404(world: World) -> None:
    feed_id = add(world.client()).json()["id"]
    world.sql("UPDATE feeds SET status = 'stopped'")
    other = world.client(2)

    assert other.get("/api/feeds").json() == {"feeds": []}
    assert code_of(other.delete(f"/api/feeds/{feed_id}")) == (404, "not_found")
    assert code_of(other.post(f"/api/feeds/{feed_id}/resume")) == (404, "not_found")
    assert world.sql("SELECT status FROM feeds") == [("stopped",)]
    assert code_of(other.delete(f"/api/feeds/{2**64}")) == (400, "invalid_request")


def test_needs_a_session_and_own_origin(world: World) -> None:
    client = world.client()
    client.cookies.clear()

    assert code_of(client.get("/api/feeds")) == (401, "unauthorized")
    assert code_of(add(client)) == (401, "unauthorized")
    evil = world.client().post(
        "/api/feeds", json={"url": FEED}, headers={"Origin": "https://evil.example"}
    )
    assert code_of(evil) == (403, "forbidden_origin")
    assert world.fetched == []


@pytest.mark.parametrize(
    "url",
    [
        "example.com",
        "ftp://example.com/",
        "http://127.0.0.1/",
        "http://2130706433/",
        "http://[::1]/",
        "http://localhost/",
        "https://user:pw@example.com/",
        "https://example.com:8080/",
        "https://app.example/feed",
        "https://sub.App.Example./feed",
        "http://ex ample.com/",
    ],
)
def test_blocked_input_is_not_fetched_or_counted(world: World, url: str) -> None:
    client = world.client()

    assert code_of(add(client, url)) == (400, "blocked_url")
    assert world.fetched == []
    assert world.sql("SELECT count(*) FROM rate_events") == [(0,)]


def test_a_host_resolving_to_an_internal_address_is_blocked(world: World) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return ["169.254.169.254"]

    client = world.client(fetch=partial(fetch_page, resolve=resolve))

    assert code_of(add(client)) == (422, "blocked_url")
    assert world.sql("SELECT count(*) FROM feeds") == [(0,)]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (FeedError("too_large"), "too_large"),
        (FeedError("http_500"), "http_500"),
        (OSError("secret"), "network"),
        (RuntimeError("secret"), "failed"),
        (b'<!DOCTYPE r [<!ENTITY a "b">]><rss>&a;</rss>', "dtd_forbidden"),
        (b"{}", "invalid_xml"),
        (b"<opml/>", "not_feed"),
        (b"<!DOCTYPE html><html></html>", "feed_not_found"),
    ],
)
def test_failures_are_reported_and_not_stored(
    world: World, body: bytes | Exception, code: str
) -> None:
    world.pages[FEED] = body

    assert code_of(add(world.client())) == (422, code)
    assert world.sql("SELECT count(*) FROM feeds") == [(0,)]
    # The addition still counts.
    assert world.sql("SELECT count(*) FROM rate_events") == [(1,)]


def test_finds_the_feed_of_a_site(world: World) -> None:
    site, moved = "https://example.com/", "https://www.example.com/blog/"
    found = "https://www.example.com/blog/rss.xml"
    world.redirects[site] = moved
    world.pages = {moved: page_linking("rss.xml"), found: RSS}
    client = world.client()

    response = add(client, site)

    assert (response.status_code, response.json()["url"]) == (201, found)
    assert world.fetched == [site, found]
    # The declared feed is known now, so it is not fetched again.
    assert add(world.client(2), site).status_code == 201
    assert world.fetched == [site, found, site]
    assert code_of(add(client, site)) == (409, "already_subscribed")


@pytest.mark.parametrize(
    ("href", "code"),
    [
        ("http://169.254.169.254/latest", "blocked_url"),
        ("https://app.example/feed", "blocked_url"),
        ("file:///etc/passwd", "blocked_url"),
        ("https://" + "a." * 1500 + "com/feed", "feed_not_found"),
        # One link is followed once: another page is not searched.
        ("/", "not_feed"),
    ],
)
def test_the_declared_link_is_checked(world: World, href: str, code: str) -> None:
    site = "https://example.com/"
    world.pages = {site: page_linking(href)}

    assert code_of(add(world.client(), site)) == (422, code)
    assert world.fetched in ([site], [site, site])
    assert world.sql("SELECT count(*) FROM feeds") == [(0,)]


def test_user_limit(world: World) -> None:
    client = world.client()
    world.existing(MAX_FEEDS_PER_USER, subscriber=1)

    assert code_of(add(client)) == (409, "feed_limit_user")
    assert world.fetched == []


def test_total_limit_rejects_only_new_feeds(world: World) -> None:
    client = world.client()
    world.existing(MAX_FEEDS)

    assert code_of(add(client)) == (409, "feed_limit_total")
    assert add(client, "https://example.org/0").status_code == 201


def test_daily_limit(world: World) -> None:
    client = world.client()
    for _ in range(ADDS_PER_DAY):
        feed_id = add(client).json()["id"]
        client.delete(f"/api/feeds/{feed_id}")

    assert code_of(add(client)) == (429, "rate_limited")
    assert len(world.fetched) == ADDS_PER_DAY
    assert add(world.client(2)).status_code == 201
    world.time += 24 * 60 * 60
    assert add(client).status_code == 201


def test_limits_hold_after_a_slow_fetch(world: World) -> None:
    client = world.client()
    world.existing(MAX_FEEDS_PER_USER - 1, subscriber=1)

    async def fetch(url: str, **_: object) -> Page:
        # Another request of the same user finishes while this one waits.
        await asyncio.to_thread(
            world.sql,
            "INSERT INTO subscriptions (user_id, feed_id) "
            "SELECT 1, id FROM feeds WHERE url = 'https://example.org/x'",
        )
        return Page(url, RSS)

    world.sql("INSERT INTO feeds (url) VALUES ('https://example.org/x')")
    client = world.client(fetch=fetch)

    assert code_of(add(client)) == (409, "feed_limit_user")


def test_resume_once_a_day(world: World) -> None:
    client = world.client()
    feed_id = add(client).json()["id"]
    resume = partial(client.post, f"/api/feeds/{feed_id}/resume")
    assert code_of(resume()) == (409, "not_stopped")
    stop = (
        "UPDATE feeds SET status = 'stopped', initialized_at = 1, etag = 'e', "
        "fail_count = 5, last_error = 'x'"
    )
    world.sql(stop)

    response = resume()

    assert (response.status_code, response.json()["status"]) == (200, "pending")
    columns = "etag, initialized_at, fail_count, last_error, next_fetch_at, resumed_at"
    assert world.sql(f"SELECT {columns} FROM feeds") == [  # noqa: S608
        (None, None, 0, None, world.time, world.time)
    ]
    world.sql(stop)
    assert code_of(resume()) == (429, "resume_limited")
    world.time += 24 * 60 * 60
    assert resume().status_code == 200


def test_notify_switch_is_the_users_own(tmp_path: Path) -> None:
    world = World(tmp_path / "app.db")
    first, second = world.client(1), world.client(2)
    feed_id = first.post("/api/feeds", json={"url": FEED}).json()["id"]
    path = f"/api/feeds/{feed_id}"

    assert second.patch(path, json={"notify": False}).status_code == 404
    response = first.patch(path, json={"notify": False})
    assert (response.status_code, response.json()["notify"]) == (200, False)
    assert first.get("/api/feeds").json()["feeds"][0]["notify"] is False
    assert first.patch(path, json={"notify": True}).json()["notify"] is True
    for body in ({"notify": 1}, {"notify": "false"}, {}):
        assert first.patch(path, json=body).status_code == 400
    other = first.patch(
        path, json={"notify": False}, headers={"Origin": "https://evil.test"}
    )
    assert other.status_code == 403
