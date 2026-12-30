"""Sends what is pending. Logs carry counts and status codes only."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters.db import connect
from adapters.delivery_store import (
    Candidate,
    Claimed,
    block,
    candidates,
    claim,
    give_up,
    invalidate,
    mark_failed,
    mark_sent,
)
from adapters.services import Deliver, ServiceError, send_webhook_message
from adapters.webhook_crypto import decrypt
from core.auth import normalize_locale
from core.delivery import MESSAGES_PER_RUN, message, rate_limit_wait

log = logging.getLogger(__name__)


async def _send(
    con: sqlite3.Connection,
    to: Candidate,
    url: str,
    rows: list[Claimed],
    send: Deliver,
    now: Callable[[], int],
) -> str:
    """Send one message and record what came of it. "ok" or an error code."""
    body = message([row.post for row in rows], normalize_locale(to.locale))
    try:
        # No transaction is open while Discord answers.
        reply = await send_webhook_message(send, url, body)
    except Exception as error:
        # The type only, unless it is ours: a message could quote the address.
        mark_failed(con, to, rows, now())
        return str(error) if isinstance(error, ServiceError) else type(error).__name__
    if 200 <= reply.status < 300:
        mark_sent(con, to, rows, now())
        return "ok"
    if reply.status == 429:
        wait = rate_limit_wait(reply.retry_after, reply.body)
        block(con, to, rows, now() + wait)
    elif reply.status in (401, 404):
        invalidate(con, to, rows)
    else:
        mark_failed(con, to, rows, now())
    return f"http_{reply.status}"


async def deliver_due(
    database_path: Path, key: bytes, send: Deliver, now: Callable[[], int]
) -> str:
    """Send at most MESSAGES_PER_RUN messages, one per user. Return log fields."""
    sent = 0
    errors: list[str] = []
    unreadable = 0
    with closing(connect(database_path)) as con:
        give_up(con, now())
        for to in candidates(con, now()):
            if sent + len(errors) >= MESSAGES_PER_RUN:
                break
            url = decrypt(key, to.user_id, to.webhook_enc)
            if url is None:
                # Not Discord's refusal: nothing is changed or counted, so that
                # the items go out once the key is back or the address saved again.
                unreadable += 1
                continue
            rows = claim(con, to, now())
            if not rows:
                continue
            code = await _send(con, to, url, rows, send, now)
            if code == "ok":
                sent += 1
            else:
                errors.append(code)
                log.warning("delivery status=failed reason=%s", code)
    fields = f" sent={sent}" if sent else ""
    fields += "".join(f" delivery_error={code}" for code in errors)
    if unreadable:
        fields += f" unreadable_webhooks={unreadable}"
    return fields
