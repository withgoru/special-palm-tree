"""Reads the pages of newly saved links. Logs carry counts and error types only."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters.db import connect
from adapters.saved_store import (
    abandoned_links,
    claim_link,
    finish_link,
    waiting_links,
)
from core.fetch import LinkFetch
from core.saved import Link, find_link

# Per run (design.md 4), one at a time. The rest wait for the next minute.
LINKS_PER_RUN = 5
# No link is started this long into a run. One can take two fetches, and the sends
# and feeds that follow need their time before the unit is killed.
START_SECONDS = 15
log = logging.getLogger(__name__)


def _finish(con: sqlite3.Connection, item_id: int, link: Link | None, now: int) -> bool:
    try:
        finish_link(con, item_id, link, now)
    except Exception as error:
        # It stays claimed: the next run finishes it with its address alone.
        log.error("link status=failed error=%s", type(error).__name__)
        return False
    return True


async def read_pending(
    database_path: Path, fetch: LinkFetch, now: Callable[[], int], started: int
) -> str:
    """Try each link once, then send it with what was read. Return log fields."""
    done: list[bool] = []
    with closing(connect(database_path)) as con:
        for item_id in abandoned_links(con):
            done.append(_finish(con, item_id, None, now()))
        for item_id in waiting_links(con, LINKS_PER_RUN):
            if now() - started >= START_SECONDS:
                break
            pending = claim_link(con, item_id)
            if pending is None:
                continue
            try:
                # No transaction is open while the network is used.
                link = await find_link(pending.url, fetch)
            except Exception as error:
                # A forbidden target, too. The message could quote the address.
                log.warning("link status=unread error=%s", type(error).__name__)
                link = None
            done.append(_finish(con, pending.item_id, link, now()))
    fields = f" links={sum(done)}" if any(done) else ""
    return fields if all(done) else f"{fields} link_error=failed"
