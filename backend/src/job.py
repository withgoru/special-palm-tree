"""One-shot periodic job, started by a timer: python src/job.py"""

import asyncio
import fcntl
import logging
import time
from collections.abc import Callable
from functools import partial

from adapters.collect import collect_due
from adapters.config import Settings, load_settings
from adapters.delivery import deliver_due
from adapters.http import fetch_page
from adapters.links import read_pending
from adapters.reminders import send_reminders
from adapters.retention import clean_up
from adapters.services import Deliver, post_message
from core.fetch import ConditionalFetch, LinkFetch


def _now() -> int:
    return int(time.time())


log = logging.getLogger(__name__)


async def work(
    settings: Settings,
    fetch: ConditionalFetch,
    send: Deliver,
    read_page: LinkFetch,
    now: Callable[[], int] = _now,
) -> str:
    """Read new links, send, then collect: a failed collection does not stop sends.

    A link is read before the sends so that it goes out in the same run. The cleanup
    comes last, so that what is still to be sent goes out first.
    """
    started = now()
    try:
        links = await read_pending(settings.database_path, read_page, now, started)
    except Exception as error:
        log.error("link status=error error=%s", type(error).__name__)
        links = " link_error=failed"
    try:
        reminded = await send_reminders(
            settings.database_path, settings.webhook_key, send, now, started
        )
    except Exception as error:
        log.error("reminder status=error error=%s", type(error).__name__)
        reminded = " reminder_error=failed"
    try:
        delivered = await deliver_due(
            settings.database_path, settings.webhook_key, send, now
        )
    except Exception as error:
        log.error("delivery status=error error=%s", type(error).__name__)
        delivered = " delivery_error=failed"
    collected = await collect_due(settings.database_path, fetch, now, started)
    try:
        cleaned = clean_up(settings.database_path, now)
    except Exception as error:
        log.error("cleanup status=error error=%s", type(error).__name__)
        cleaned = " cleanup_error=failed"
    return collected + links + reminded + delivered + cleaned


def run(settings: Settings) -> str:
    lock_path = settings.database_path.with_name("job.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            # Released when the file closes, also if the process is killed.
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "job status=skipped reason=already_running"
        fetch = partial(fetch_page, service_domain=settings.service_domain)
        return asyncio.run(work(settings, fetch, post_message, fetch))


if __name__ == "__main__":
    print(run(load_settings()))
