import asyncio
import fcntl
from contextlib import closing
from email.utils import formatdate
from pathlib import Path

import httpcore
import pytest

from adapters.collect import FEEDS_PER_RUN, START_SECONDS, collect_due
from adapters.config import Settings
from adapters.db import connect, migrate
from adapters.delivery_store import BATCH
from adapters.feed_store import COLLECTED_AT
from core.auth import DAY
from core.feed import FeedError
from core.fetch import Page
from core.schedule import (
    INTERVAL,
    MAX_CRASHES,
    MAX_FAILURES,
    MAX_SENT_AGE,
    retry_delay,
)
from job import run

NOW = 1_000_000


def settings(tmp_path: Path) -> Settings:
    path = tmp_path / "data" / "app.db"
    with closing(connect(path)) as con:
        migrate(con)
    return Settings(database_path=path, service_domain="")


def sql(path: Path, query: str, *values: object) -> list[tuple[object, ...]]:
    with closing(connect(path)) as con:
        return con.execute(query, values).fetchall()


def pending(path: Path, url: str) -> None:
    sql(path, "INSERT INTO feeds (url, next_fetch_at) VALUES (?, 0)", url)


def collect(
    path: Path,
    result: bytes | Page | BaseException,
    now: int = NOW,
    sent: list[tuple[str | None, str | None]] | None = None,
) -> str:
    async def fetch(
        url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Page:
        if sent is not None:
            sent.append((etag, last_modified))
        if isinstance(result, BaseException):
            raise result
        return result if isinstance(result, Page) else Page(url, result)

    return asyncio.run(collect_due(path, fetch, lambda: now))


def rss(*guids: object) -> bytes:
    items = "".join(f"<item><guid>{n}</guid><title>t{n}</title></item>" for n in guids)
    return f"<rss><channel>{items}</channel></rss>".encode()


def collected(tmp_path: Path, *guids: object) -> Path:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")
    collect(path, rss(*guids))
    return path


def test_runs_with_nothing_to_do(tmp_path: Path) -> None:
    assert run(settings(tmp_path)) == "job status=ok feeds=0 failed=0"
    # The lock is released after a run.
    assert run(settings(tmp_path)) == "job status=ok feeds=0 failed=0"


def test_does_not_overlap(tmp_path: Path) -> None:
    config = settings(tmp_path)
    with (tmp_path / "data" / "job.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        assert run(config) == "job status=skipped reason=already_running"


def test_first_collection(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")
    items = "".join(
        f"<item><guid>{n}</guid><link>/{n}</link><title>t{n}</title></item>"
        for n in range(60)
    )
    data = f"<rss><channel><title>secret</title>{items}</channel></rss>".encode()

    assert collect(path, data) == "job status=ok feeds=1 failed=0"

    assert sql(path, "SELECT status, title, initialized_at, fail_count FROM feeds") == [
        ("ok", "secret", NOW, 0)
    ]
    assert sql(path, "SELECT count(*), sum(title != '') FROM items") == [(60, 50)]
    newest = "SELECT title, url, created_at FROM items ORDER BY id DESC LIMIT 1"
    assert sql(path, newest) == [("t0", "https://example.com/0", NOW)]
    assert collect(path, data, NOW + INTERVAL - 1).startswith("job status=ok feeds=0")


def test_takes_a_few_feeds_per_run(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    for n in range(FEEDS_PER_RUN + 1):
        pending(path, f"https://example.com/{n}")

    assert collect(path, b"<rss/>").startswith(f"job status=ok feeds={FEEDS_PER_RUN} ")
    assert collect(path, b"<rss/>") == "job status=ok feeds=1 failed=0"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (FeedError("http_500"), "http_500"),
        (httpcore.ConnectError("https://token@x"), "network"),
        (ValueError("https://token@x"), "failed"),
    ],
)
def test_failures_keep_only_a_code(tmp_path: Path, error: Exception, code: str) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")

    assert collect(path, error) == f"job status=ok feeds=1 failed=1 error={code}"
    assert sql(path, "SELECT status, last_error, fail_count FROM feeds") == [
        ("error", code, 1)
    ]


def test_gives_up_a_feed_that_keeps_killing_the_job(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")
    for n in range(MAX_CRASHES):
        with pytest.raises(KeyboardInterrupt):
            collect(path, KeyboardInterrupt(), NOW + n * DAY)

    later = NOW + MAX_CRASHES * DAY
    with pytest.raises(KeyboardInterrupt):
        collect(path, KeyboardInterrupt(), later)

    # Marked, and still retried with a growing interval.
    assert sql(path, "SELECT status, last_error, next_fetch_at FROM feeds") == [
        ("error", "failed", later + retry_delay(MAX_CRASHES))
    ]


def test_drops_the_result_if_the_feed_was_removed(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")

    async def fetch(url: str, **_: str | None) -> Page:
        sql(path, "DELETE FROM feeds")
        return Page(url, b"<rss><channel><item/></channel></rss>")

    asyncio.run(collect_due(path, fetch, lambda: NOW))

    assert sql(path, "SELECT count(*) FROM items") == [(0,)]


def test_stores_only_new_items(tmp_path: Path) -> None:
    path = collected(tmp_path, 1, 2)

    collect(path, rss(3, 3, 2, 1), NOW + INTERVAL)

    assert sql(path, "SELECT title FROM items ORDER BY id") == [
        ("t2",),
        ("t1",),
        ("t3",),
    ]
    assert sql(
        path,
        "SELECT initialized_at, last_success_at, next_fetch_at, fail_count FROM feeds",
    ) == [(NOW, NOW + INTERVAL, NOW + 2 * INTERVAL, 0)]


def test_conditional_request_and_304(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")
    sent: list[tuple[str | None, str | None]] = []
    collect(path, Page("u", rss(1), '"a"', "yesterday"), sent=sent)
    unchanged = Page("u", b"", None, None, not_modified=True)

    result = collect(path, unchanged, NOW + INTERVAL, sent)

    assert result == "job status=ok feeds=1 failed=0"
    assert sent == [(None, None), ('"a"', "yesterday")]
    assert sql(
        path,
        "SELECT status, etag, last_modified, last_success_at, fail_count FROM feeds",
    ) == [("ok", '"a"', "yesterday", NOW + INTERVAL, 0)]
    assert sql(path, "SELECT count(*) FROM items") == [(1,)]


def test_backs_off_and_marks_an_error_after_repeated_failures(tmp_path: Path) -> None:
    path = collected(tmp_path, 1)
    now = NOW + INTERVAL
    for n in range(1, MAX_FAILURES + 1):
        collect(path, FeedError("http_500"), now)
        ((status, next_at),) = sql(path, "SELECT status, next_fetch_at FROM feeds")
        assert status == ("error" if n == MAX_FAILURES else "ok")
        assert next_at == now + min(INTERVAL * 2 ** (n - 1), DAY)
        now += DAY

    collect(path, rss(1), now)

    assert sql(path, "SELECT status, last_error, fail_count FROM feeds") == [
        ("ok", None, 0)
    ]


def test_waits_as_long_as_retry_after_asks(tmp_path: Path) -> None:
    path = collected(tmp_path, 1)

    collect(path, FeedError("http_429", "7200"), NOW + INTERVAL)

    assert sql(path, "SELECT next_fetch_at, last_error FROM feeds") == [
        (NOW + INTERVAL + 7200, "http_429")
    ]


@pytest.mark.parametrize("earlier", [0, 151])
def test_stops_a_flooding_feed(tmp_path: Path, earlier: int) -> None:
    path = collected(tmp_path, "first")
    for n in range(earlier):
        sql(
            path,
            "INSERT INTO items (feed_id, dedupe_key, created_at) VALUES (1, ?, ?)",
            f"k{n}",
            NOW + 1,
        )
    new = 50 if earlier else 51

    result = collect(path, rss("first", *range(new)), NOW + INTERVAL)

    assert result == "job status=ok feeds=1 failed=0 stopped=1"
    assert sql(path, "SELECT status FROM feeds") == [("stopped",)]
    assert sql(path, "SELECT count(*) FROM items") == [(1 + earlier,)]
    later = NOW + 10 * DAY
    assert collect(path, rss(), later) == "job status=ok feeds=0 failed=0"


def test_accepts_items_up_to_the_limit(tmp_path: Path) -> None:
    path = collected(tmp_path, "first")

    collect(path, rss("first", *range(50)), NOW + INTERVAL)

    assert sql(path, "SELECT status FROM feeds") == [("ok",)]
    assert sql(path, "SELECT count(*) FROM items") == [(51,)]


def test_pending_feeds_go_first(tmp_path: Path) -> None:
    path = collected(tmp_path, 1)
    sql(path, "UPDATE feeds SET next_fetch_at = 0")
    for n in range(FEEDS_PER_RUN):
        sql(
            path,
            "INSERT INTO feeds (url, next_fetch_at) VALUES (?, ?)",
            f"https://example.com/{n}",
            NOW,
        )

    collect(path, rss(1))

    assert sql(path, "SELECT count(*) FROM feeds WHERE status = 'pending'") == [(0,)]
    assert sql(path, "SELECT next_fetch_at FROM feeds WHERE id = 1") == [(0,)]


def test_records_the_run_and_starts_nothing_late(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    for n in range(2):
        pending(path, f"https://example.com/{n}")
    clock = [NOW]

    async def fetch(url: str, **_: str | None) -> Page:
        clock[0] += START_SECONDS
        return Page(url, rss())

    result = asyncio.run(collect_due(path, fetch, lambda: clock[0]))

    assert result == "job status=ok feeds=1 failed=0"
    assert sql(path, "SELECT key, value FROM app_state") == [
        (COLLECTED_AT, str(clock[0]))
    ]


def subscribed(tmp_path: Path) -> Path:
    """A collected feed with a subscriber who gets its posts."""
    path = collected(tmp_path, "old")
    sql(
        path,
        "INSERT INTO users (id, email, created_at, webhook_status) "
        "VALUES (1, 'a@example.com', 0, 'ok')",
    )
    sql(
        path,
        "INSERT INTO subscriptions (user_id, feed_id, notify, created_at) "
        "SELECT 1, id, 1, 0 FROM feeds",
    )
    return path


def queued(path: Path) -> list[str]:
    rows = sql(
        path,
        "SELECT items.title FROM deliveries JOIN items ON items.id = item_id "
        "ORDER BY items.title",
    )
    return [str(title) for (title,) in rows]


def test_a_feed_with_nothing_known_sends_only_a_few(tmp_path: Path) -> None:
    path = subscribed(tmp_path)

    collect(path, rss(*range(10, 30)), NOW + INTERVAL)

    assert len(queued(path)) == BATCH
    assert sql(path, "SELECT count(*) FROM items") == [(21,)]


def test_new_posts_beside_known_ones_are_all_sent(tmp_path: Path) -> None:
    path = subscribed(tmp_path)

    collect(path, rss(*range(10, 30), "old"), NOW + INTERVAL)

    assert len(queued(path)) == 20


def test_an_old_date_is_listed_but_not_sent(tmp_path: Path) -> None:
    path = subscribed(tmp_path)
    now = 100 * DAY

    def item(guid: str, date: str) -> str:
        return f"<item><guid>{guid}</guid><title>{guid}</title>{date}</item>"

    stale = f"<pubDate>{formatdate(now - MAX_SENT_AGE - 1, usegmt=True)}</pubDate>"
    edge = f"<pubDate>{formatdate(now - MAX_SENT_AGE, usegmt=True)}</pubDate>"
    items = item("old", "") + item("stale", stale) + item("edge", edge)
    data = f"<rss><channel>{items}{item('undated', '')}</channel></rss>"

    collect(path, data.encode(), now)

    assert queued(path) == ["edge", "undated"]
    assert sql(path, "SELECT count(*) FROM items") == [(4,)]
