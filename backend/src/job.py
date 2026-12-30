"""One-shot periodic job, started by a timer: python src/job.py"""

import asyncio
import fcntl
import time
from functools import partial

from adapters.collect import collect_pending
from adapters.config import Settings, load_settings
from adapters.http import fetch_page


def _now() -> int:
    return int(time.time())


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
        return asyncio.run(collect_pending(settings.database_path, fetch, _now))


if __name__ == "__main__":
    print(run(load_settings()))
