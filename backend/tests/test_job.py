import asyncio
import fcntl
from contextlib import closing
from pathlib import Path

import httpcore
import pytest

from adapters.collect import FEEDS_PER_RUN, collect_pending
from adapters.config import Settings
from adapters.db import connect, migrate
from adapters.feed_store import MAX_CRASHES, RETRY_SECONDS
from core.feed import FeedError
from core.fetch import Page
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


def collect(path: Path, result: bytes | BaseException, now: int = NOW) -> str:
    async def fetch(url: str) -> Page:
        if isinstance(result, BaseException):
            raise result
        return Page(url, result)

    return asyncio.run(collect_pending(path, fetch, lambda: now))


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
    assert collect(path, data, NOW + 10**6) == "job status=ok feeds=0 failed=0"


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
            collect(path, KeyboardInterrupt(), NOW + n * RETRY_SECONDS)

    later = NOW + MAX_CRASHES * RETRY_SECONDS
    assert collect(path, b"<rss/>", later) == "job status=ok feeds=0 failed=0"
    assert sql(path, "SELECT status, last_error FROM feeds") == [("error", "failed")]


def test_drops_the_result_if_the_feed_was_removed(tmp_path: Path) -> None:
    path = settings(tmp_path).database_path
    pending(path, "https://example.com/feed")

    async def fetch(url: str) -> Page:
        sql(path, "DELETE FROM feeds")
        return Page(url, b"<rss><channel><item/></channel></rss>")

    asyncio.run(collect_pending(path, fetch, lambda: NOW))

    assert sql(path, "SELECT count(*) FROM items") == [(0,)]
