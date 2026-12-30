"""First collection of pending feeds. Logs carry counts and status codes only."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters.db import connect
from adapters.feed_store import claim_pending, give_up_crashed, save_failure, save_first
from adapters.http import error_code
from core.feed import read_feed
from core.fetch import Fetch
from core.items import clean_title, first_rows

# Per run (design.md 4). One at a time, to bound memory.
FEEDS_PER_RUN = 3
log = logging.getLogger(__name__)


async def collect_pending(
    database_path: Path, fetch: Fetch, now: Callable[[], int]
) -> str:
    codes: list[str] = []
    with closing(connect(database_path)) as con:
        give_up_crashed(con, now())
        for _ in range(FEEDS_PER_RUN):
            claimed = claim_pending(con, now())
            if claimed is None:
                break
            feed_id, url = claimed
            try:
                # No transaction is open while the network is used.
                page = await fetch(url)
                feed = await asyncio.to_thread(read_feed, page.body)
                rows = await asyncio.to_thread(first_rows, feed.items, page.url)
                save_first(con, feed_id, clean_title(feed.title), rows, now())
                codes.append("ok")
            except Exception as error:
                code = error_code(error)
                if code == "failed":
                    # The message may contain the URL, so log the type name only.
                    log.error("feed status=failed error=%s", type(error).__name__)
                save_failure(con, feed_id, code)
                codes.append(code)
    failed = "".join(f" error={code}" for code in codes if code != "ok")
    failures = len(codes) - codes.count("ok")
    return f"job status=ok feeds={len(codes)} failed={failures}{failed}"
