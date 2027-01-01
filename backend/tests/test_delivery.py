import asyncio
import json
import logging
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from adapters.config import Settings
from adapters.db import connect, migrate, write
from adapters.feed_store import reserve, set_notify, unsubscribe
from adapters.services import Reply, ServiceError
from adapters.webhook_crypto import encrypt
from core.auth import DAY
from core.delivery import MAX_ATTEMPTS, Post, message, rate_limit_wait
from core.fetch import Page
from core.schedule import INTERVAL
from job import work

NOW = 1_000_000
KEY = bytes(range(32))
TOKEN = "Secret-token_0123456789abcdefWXYZ"
FEED = "https://example.com/feed"


def hook(user: int) -> str:
    return f"https://discord.com/api/webhooks/{user}/{TOKEN}"


def rss(*guids: object) -> bytes:
    items = "".join(f"<item><guid>{n}</guid><title>t{n}</title></item>" for n in guids)
    return f"<rss><channel><title>Feed</title>{items}</channel></rss>".encode()


class World:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.time = NOW
        self.page = rss()
        self.sent: list[tuple[str, list[str]]] = []
        self.answer: Reply | Exception = Reply(204, b"")
        self.during: Callable[[], object] = lambda: None
        with closing(connect(path)) as con:
            migrate(con)

    def sql(self, query: str, *values: object) -> list[tuple[object, ...]]:
        with closing(connect(self.path)) as con:
            return con.execute(query, values).fetchall()

    def user(self, user: int, webhook: bool = True) -> None:
        self.sql(
            "INSERT INTO users (id, email) VALUES (?, ?)", user, f"u{user}@example.com"
        )
        if webhook:
            self.hook(user, hook(user))

    def hook(self, user: int, url: str) -> None:
        self.sql(
            "UPDATE users SET webhook_enc = ?, webhook_status = 'ok', "
            "webhook_blocked_until = NULL WHERE id = ?",
            encrypt(KEY, user, url),
            user,
        )

    def subscribe(self, user: int, url: str = FEED) -> None:
        with closing(connect(self.path)) as con:
            if reserve(con, user, url, self.time) is None:
                con.execute(
                    "INSERT INTO feeds (url, next_fetch_at) VALUES (?, 0)", (url,)
                )
                reserve(con, user, url, self.time)

    def notify(self, user: int, on: bool) -> None:
        with closing(connect(self.path)) as con:
            assert set_notify(con, user, 1, on)

    async def send(self, url: str, body: bytes) -> Reply:
        payload = json.loads(body)
        assert payload["allowed_mentions"] == {"parse": []}
        assert url.endswith("?wait=true")
        address = url.removesuffix("?wait=true")
        self.sent.append((address, [embed["title"] for embed in payload["embeds"]]))
        self.during()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def fetch(self, url: str, **_: str | None) -> Page:
        return Page(url, self.page)

    async def read_page(self, url: str, **_: object) -> Page:
        return Page(url, b"")

    def run(self, later: int = 60, key: bytes = KEY) -> str:
        self.time += later
        settings = Settings(database_path=self.path, service_domain="", webhook_key=key)
        return asyncio.run(
            work(settings, self.fetch, self.send, self.read_page, lambda: self.time)
        )

    def collect(self, *guids: object) -> None:
        self.page = rss(*guids)
        self.run(INTERVAL)

    def deliveries(self, user: int = 1) -> list[tuple[object, ...]]:
        return self.sql(
            "SELECT title, status, attempts FROM deliveries JOIN items "
            "ON items.id = item_id WHERE user_id = ? ORDER BY item_id",
            user,
        )

    def titles(self) -> list[list[str]]:
        return [titles for _, titles in self.sent]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path / "app.db")


def subscribed(world: World, *guids: object) -> World:
    """User 1, a collected feed and nothing pending."""
    world.user(1)
    world.subscribe(1)
    world.page = rss(*guids)
    world.run()
    world.run()
    world.sent.clear()
    return world


def test_first_collection_sends_the_latest_five_next_run(world: World) -> None:
    world.user(1)
    world.subscribe(1)
    # Newest first, as feeds are.
    world.page = rss(*range(8))

    assert world.run() == "job status=ok feeds=1 failed=0"
    assert world.sent == []
    assert world.run() == "job status=ok feeds=0 failed=0 sent=1"

    assert world.titles() == [["t4", "t3", "t2", "t1", "t0"]]
    assert world.sql("SELECT first_sent_at FROM subscriptions") == [(world.time,)]
    world.run()
    assert len(world.sent) == 1


def test_new_subscriber_of_a_known_feed_gets_the_latest_five(world: World) -> None:
    subscribed(world, *range(8))
    world.user(2)
    world.subscribe(2)

    world.run()

    assert world.sent == [(hook(2), ["t4", "t3", "t2", "t1", "t0"])]


def test_later_items_go_in_messages_of_five_without_repeats(world: World) -> None:
    subscribed(world, "a")
    world.collect("a", *range(12))
    for _ in range(4):
        world.run()

    assert [len(titles) for titles in world.titles()] == [5, 5, 2]
    assert len({title for titles in world.titles() for title in titles}) == 12


def test_nothing_is_queued_without_a_webhook(world: World) -> None:
    world.user(1, webhook=False)
    world.subscribe(1)
    world.collect(1, 2)
    world.hook(1, hook(1))
    world.run()

    assert world.sent == []
    assert world.deliveries() == []


def test_switch_off_drops_pending_and_on_skips_the_past(world: World) -> None:
    subscribed(world, "a")
    world.collect("a", "b")

    world.notify(1, False)
    assert [row[0] for row in world.deliveries()] == ["ta"]
    world.collect("a", "b", "c")
    world.notify(1, True)
    world.run()
    assert world.sent == []

    world.collect("a", "b", "c", "d")
    world.run()
    assert world.titles() == [["td"]]


def test_two_messages_a_run_one_per_user_longest_waiting_first(world: World) -> None:
    for user in (1, 2, 3):
        world.user(user)
    world.subscribe(1)
    world.page = rss()
    world.run()
    world.subscribe(2)
    world.subscribe(3)
    world.collect(*range(7))
    world.sql("UPDATE deliveries SET next_attempt_at = user_id")

    world.run()
    assert [url for url, _ in world.sent] == [hook(1), hook(2)]
    world.run()
    assert [url for url, _ in world.sent][2:] == [hook(1), hook(2)]
    world.run()
    assert [url for url, _ in world.sent][4:] == [hook(3)]


def test_one_message_holds_one_feed(world: World) -> None:
    subscribed(world, "a")
    world.subscribe(1, "https://example.com/other")
    world.collect()
    world.sql(
        "INSERT INTO items (feed_id, dedupe_key, title) "
        "VALUES (1, 'x', 'x'), (2, 'y', 'y')"
    )
    world.sql(
        "INSERT INTO deliveries (user_id, item_id, next_attempt_at) "
        "SELECT 1, id, 0 FROM items WHERE title IN ('x', 'y')"
    )

    world.run()
    world.run()

    assert world.titles() == [["x"], ["y"]]


@pytest.mark.parametrize("answer", [Reply(500, b""), Reply(302, b""), Reply(400, b"")])
def test_retries_after_1_2_4_8_minutes_then_fails(world: World, answer: Reply) -> None:
    subscribed(world)
    world.collect("a")
    world.answer = answer
    world.run()
    for attempt, minutes in enumerate((1, 2, 4, 8), start=2):
        assert world.deliveries() == [("ta", "pending", attempt - 1)]
        world.run(60 * minutes - 1)
        assert len(world.sent) == attempt - 1
        world.run(1)
        assert len(world.sent) == attempt

    assert world.deliveries() == [("ta", "failed", MAX_ATTEMPTS)]
    world.run(DAY)
    assert len(world.sent) == MAX_ATTEMPTS


def test_an_item_is_sent_alone_after_two_failures(world: World) -> None:
    subscribed(world)
    world.collect("a", "b")
    world.answer = Reply(400, b"")
    for _ in range(3):
        world.run(600)

    assert [len(titles) for titles in world.titles()] == [2, 2, 1]


def test_a_killed_run_is_not_repeated_at_once_or_for_ever(world: World) -> None:
    subscribed(world)
    world.collect("a")
    world.answer = Reply(204, b"")

    def kill() -> None:
        raise KeyboardInterrupt

    world.during = kill
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(KeyboardInterrupt):
            world.run(600)
    world.during = lambda: None
    world.run(0)
    assert len(world.sent) == MAX_ATTEMPTS
    world.run(1000)

    assert len(world.sent) == MAX_ATTEMPTS
    assert world.deliveries() == [("ta", "failed", MAX_ATTEMPTS)]


@pytest.mark.parametrize(
    ("header", "body", "wait"),
    [
        ("120", b"", 120),
        (None, b'{"retry_after": 90.2}', 91),
        ("5", b'{"retry_after": 300}', 300),
        ("junk", b"[1]", 60),
        (None, b'{"retry_after": "inf"}', 60),
        ("999999999", b"", DAY),
    ],
)
def test_rate_limit_wait(header: str | None, body: bytes, wait: int) -> None:
    assert rate_limit_wait(header, body) == wait


def test_429_holds_that_user_only_and_counts_nothing(world: World) -> None:
    subscribed(world)
    world.collect("a")
    world.answer = Reply(429, b'{"retry_after": 600}')
    world.run()
    assert world.deliveries() == [("ta", "pending", 0)]
    world.answer = Reply(204, b"")
    world.run(599)
    assert len(world.sent) == 1
    world.run(1)
    assert world.deliveries() == [("ta", "sent", 1)]


@pytest.mark.parametrize("status", [401, 404])
def test_unknown_webhook_is_marked_and_its_queue_dropped(
    world: World, status: int
) -> None:
    subscribed(world, "old")
    world.collect("old", *range(7))
    world.answer = Reply(status, b"")

    assert world.run().endswith(f" delivery_error=http_{status}")

    assert world.sql("SELECT webhook_status FROM users") == [("invalid",)]
    assert world.deliveries() == [("told", "sent", 1)]


@pytest.mark.parametrize("status", [401, 404, 429])
def test_a_webhook_replaced_during_the_send_is_left_alone(
    world: World, status: int
) -> None:
    subscribed(world)
    world.collect("a")
    new = hook(9)
    world.answer = Reply(status, b"")
    world.during = lambda: world.hook(1, new)

    world.run()

    assert world.sql("SELECT webhook_status, webhook_blocked_until FROM users") == [
        ("ok", None)
    ]
    assert world.deliveries() == [("ta", "pending", 0)]
    world.answer, world.during = Reply(204, b""), lambda: None
    world.run()
    assert world.sent[-1] == (new, ["ta"])


def test_switched_off_during_the_send(world: World) -> None:
    subscribed(world)
    world.collect("a")
    world.during = lambda: world.notify(1, False)

    world.run()

    assert world.deliveries() == []


def test_no_transaction_is_open_during_the_send(world: World) -> None:
    subscribed(world)
    world.collect("a")

    def other_writer() -> None:
        with closing(connect(world.path)) as con:
            con.execute("PRAGMA busy_timeout = 0")
            with write(con):
                con.execute("UPDATE users SET locale = 'ko'")

    world.during = other_writer
    assert world.run().endswith("sent=1")


def test_unreadable_webhook_changes_nothing_and_blocks_nobody(world: World) -> None:
    for user in (1, 2, 3):
        world.user(user)
    world.subscribe(1)
    world.subscribe(2)
    world.subscribe(3)
    world.collect("a")
    for user in (1, 2):
        world.sql("UPDATE users SET webhook_enc = 'broken' WHERE id = ?", user)

    assert world.run() == (
        "job status=ok feeds=0 failed=0 sent=1 unreadable_webhooks=2"
    )
    assert world.sql("SELECT DISTINCT webhook_status FROM users") == [("ok",)]
    assert world.deliveries(1) == [("ta", "pending", 0)]


def test_without_the_key_nothing_is_sent(world: World) -> None:
    subscribed(world)
    world.collect("a")

    assert world.run(key=b"").endswith(" unreadable_webhooks=1")
    assert world.deliveries() == [("ta", "pending", 0)]


@pytest.mark.parametrize(
    ("error", "code"),
    [(ServiceError("timeout"), "timeout"), (RuntimeError(hook(1)), "RuntimeError")],
)
def test_the_address_is_not_logged(
    world: World, caplog: pytest.LogCaptureFixture, error: Exception, code: str
) -> None:
    caplog.set_level(logging.DEBUG)
    subscribed(world)
    world.collect("a")
    world.answer = error

    line = world.run()

    assert line.endswith(f" delivery_error={code}")
    assert TOKEN not in line + caplog.text


def test_collection_runs_if_delivery_breaks(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object) -> str:
        raise RuntimeError

    subscribed(world)
    world.sql("UPDATE feeds SET next_fetch_at = 0")
    monkeypatch.setattr("job.deliver_due", broken)

    assert world.run() == "job status=ok feeds=1 failed=0 delivery_error=failed"


def test_unsubscribing_drops_the_queue(world: World) -> None:
    subscribed(world)
    world.collect("a")
    with closing(connect(world.path)) as con:
        assert unsubscribe(con, 1, 1)
    world.run()

    assert world.sent == []


def test_message_stays_within_discord_limits_with_hostile_text() -> None:
    post = Post(
        "https://example.com/" + "가 " * 600,
        "*😀[x](https://evil.example) @everyone <@1>" * 100,
        "\\" * 1000,
        "s" * 1000,
    )
    body = json.loads(message([post] * 9, "en"))

    def units(text: str) -> int:
        return len(text.encode("utf-16-le")) // 2

    total = 0
    assert len(body["embeds"]) == 5
    for embed in body["embeds"]:
        assert units(embed["title"]) <= 256
        assert "[x](" not in embed["title"]
        assert "url" not in embed
        description = embed["description"]
        assert (len(description) - len(description.rstrip("\\"))) % 2 == 0
        total += units(embed["title"]) + units(description)
        total += units(embed["footer"]["text"])
    assert total <= 6000


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a b?q=%20#c", "https://example.com/a%20b?q=%20#c"),
        ("https://한글.example/", "https://xn--bj0bj06e.example/"),
        ("http://localhost/", None),
        ("http:///path", None),
        ("ftp://example.com/", None),
        ("https://exa mple.com/", None),
        ("https://example.com:x/", None),
        ("", None),
    ],
)
def test_only_well_formed_links_are_sent(url: str, expected: str | None) -> None:
    (embed,) = json.loads(message([Post(url, "", "", "")], "ko"))["embeds"]
    assert embed.get("url") == expected
    assert embed["title"] == "제목 없음"


def test_429_moves_the_items_behind_others(world: World) -> None:
    subscribed(world)
    world.collect("a")
    world.answer = Reply(429, b'{"retry_after": 600}')
    world.run()

    assert world.sql(
        "SELECT next_attempt_at = users.webhook_blocked_until "
        "FROM deliveries JOIN users ON users.id = deliveries.user_id"
    ) == [(1,)]
