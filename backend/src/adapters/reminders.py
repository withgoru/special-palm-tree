"""Sends the reminders that are due. Logs carry counts and status codes only."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters import reminder_store as store
from adapters.db import connect
from adapters.services import Deliver, ServiceError, send_webhook_message
from adapters.webhook_crypto import decrypt
from core.auth import normalize_locale
from core.delivery import MAX_ATTEMPTS, message, rate_limit_wait
from core.reminder import latest_today, when

# Messages per run, one per user with up to BATCH links (design.md 4).
REMINDER_MESSAGES = 2
# No message is started this long into a run: collection still needs its time.
START_SECONDS = 30
log = logging.getLogger(__name__)


def _settle(con: sqlite3.Connection, now: int) -> list[list[store.Waiting]]:
    """End what will not be sent. Return what is to be sent now, by user."""
    missed: list[store.Waiting] = []
    read: list[store.Waiting] = []
    send: dict[int, list[store.Waiting]] = {}
    for row in store.waiting(con, latest_today(now)):
        due = when(row.on_date, row.minute, row.time_zone, now)
        if due == "wait":
            continue
        if due == "over":
            missed.append(row)
        elif row.read:
            read.append(row)
        elif row.webhook_status != "ok" or row.webhook_enc is None:
            # Not connected at its time: it is not sent later.
            missed.append(row)
        elif row.next_attempt_at > now or row.blocked_until > now:
            continue
        elif row.attempts >= MAX_ATTEMPTS:
            # The last attempt ended without a recorded result.
            missed.append(row)
        else:
            send.setdefault(row.user_id, []).append(row)
    store.close(con, missed, "missed")
    store.close(con, read, "read")
    return list(send.values())


async def _send(
    con: sqlite3.Connection,
    row: store.Waiting,
    url: str,
    rows: list[store.Claimed],
    send: Deliver,
    now: Callable[[], int],
) -> str:
    """Send one message and record what came of it. "ok" or an error code."""
    body = message([r.post for r in rows], normalize_locale(row.locale))
    try:
        # No transaction is open while Discord answers.
        reply = await send_webhook_message(send, url, body)
    except Exception as error:
        # The type only, unless it is ours: a message could quote the address.
        store.mark_failed(con, rows)
        return str(error) if isinstance(error, ServiceError) else type(error).__name__
    if 200 <= reply.status < 300:
        store.mark_sent(con, rows)
        return "ok"
    if reply.status == 429:
        until = now() + rate_limit_wait(reply.retry_after, reply.body)
        store.block(con, row.user_id, row.webhook_enc, rows, until)
    elif reply.status in (401, 404):
        store.invalidate(con, row.user_id, row.webhook_enc, rows)
    else:
        store.mark_failed(con, rows)
    return f"http_{reply.status}"


async def send_reminders(
    database_path: Path,
    key: bytes,
    send: Deliver,
    now: Callable[[], int],
    started: int,
) -> str:
    """Send at most REMINDER_MESSAGES messages. Return log fields."""
    sent = 0
    errors: list[str] = []
    unreadable = 0
    with closing(connect(database_path)) as con:
        for rows in _settle(con, now()):
            if sent + len(errors) >= REMINDER_MESSAGES:
                break
            if now() - started >= START_SECONDS:
                break
            first = rows[0]
            assert first.webhook_enc is not None  # noqa: S101 (see _settle)
            url = decrypt(key, first.user_id, first.webhook_enc)
            if url is None:
                # It waits: the key may be back before the day is over.
                unreadable += 1
                continue
            claimed = store.claim(con, rows, now())
            if not claimed:
                continue
            code = await _send(con, first, url, claimed, send, now)
            if code == "ok":
                sent += 1
            else:
                errors.append(code)
                log.warning("reminder status=failed reason=%s", code)
    fields = f" reminders={sent}" if sent else ""
    fields += "".join(f" reminder_error={code}" for code in errors)
    if unreadable:
        fields += f" unreadable_webhooks={unreadable}"
    return fields
