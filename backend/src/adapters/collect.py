"""Periodic collection of due feeds. Logs carry counts and status codes only."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters.db import connect
from adapters.feed_store import (
    Claim,
    claim_due,
    give_up_crashed,
    has_items,
    known_keys,
    record_collected,
    save_failure,
    save_items,
    save_not_modified,
    stop,
    stored_today,
)
from adapters.http import error_code
from core.feed import FeedError, read_feed
from core.fetch import ConditionalFetch
from core.items import clean_title, dedupe_key, first_rows
from core.schedule import is_flood, retry_after_seconds

# Per run (design.md 4). One at a time, to bound memory and load on each host.
FEEDS_PER_RUN = 3
# No feed is started this long into a run: the unit is killed after 90 seconds.
START_SECONDS = 45
log = logging.getLogger(__name__)


async def _collect(
    con: sqlite3.Connection,
    claim: Claim,
    fetch: ConditionalFetch,
    now: Callable[[], int],
) -> str:
    """Fetch and store one feed. Return "ok" or "stopped"."""
    # No transaction is open while the network is used.
    if claim.initialized_at is None:
        page = await fetch(claim.url)
    else:
        page = await fetch(
            claim.url, etag=claim.etag, last_modified=claim.last_modified
        )
    if page.not_modified:
        save_not_modified(con, claim, page.etag, page.last_modified, now())
        return "ok"
    feed = await asyncio.to_thread(read_feed, page.body)
    items = feed.items
    renewed = False
    if claim.initialized_at is not None:
        keys = {dedupe_key(item) for item in items}
        known = known_keys(con, claim.id, list(keys))
        # A feed that never held a post has nothing to be told apart from.
        renewed = bool(keys) and not known and has_items(con, claim.id)
        items = [item for item in items if dedupe_key(item) not in known]
        if is_flood(len(keys - known), stored_today(con, claim, now())):
            stop(con, claim.id)
            return "stopped"
    rows = await asyncio.to_thread(first_rows, items, page.url)
    title = clean_title(feed.title)
    save_items(con, claim, title, rows, page.etag, page.last_modified, now(), renewed)
    return "ok"


async def collect_due(
    database_path: Path,
    fetch: ConditionalFetch,
    now: Callable[[], int],
    started: int | None = None,
) -> str:
    """started: when the run began, if it did other work first."""
    codes: list[str] = []
    if started is None:
        started = now()
    with closing(connect(database_path)) as con:
        give_up_crashed(con, started)
        while len(codes) < FEEDS_PER_RUN and now() - started < START_SECONDS:
            claim = claim_due(con, now())
            if claim is None:
                break
            try:
                codes.append(await _collect(con, claim, fetch, now))
            except Exception as error:
                code = error_code(error)
                if code == "failed":
                    # The message may contain the URL, so log the type name only.
                    log.error("feed status=failed error=%s", type(error).__name__)
                wait = error.retry_after if isinstance(error, FeedError) else None
                failed_at = now()
                not_before = failed_at + retry_after_seconds(wait, failed_at)
                save_failure(con, claim, code, not_before)
                codes.append(code)
        # A run that reached its end is healthy, whatever single feeds did.
        record_collected(con, now())
    errors = [code for code in codes if code not in ("ok", "stopped")]
    failed = "".join(f" error={code}" for code in errors)
    stopped = codes.count("stopped")
    stopped_text = f" stopped={stopped}" if stopped else ""
    return (
        f"job status=ok feeds={len(codes)} failed={len(errors)}{failed}{stopped_text}"
    )
