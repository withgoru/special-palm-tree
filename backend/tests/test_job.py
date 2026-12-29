import fcntl
from pathlib import Path

from adapters.config import Settings
from job import run


def settings(tmp_path: Path) -> Settings:
    return Settings(tmp_path / "data" / "app.db", "http://localhost/", "")


def test_logs_a_blocked_url(tmp_path: Path) -> None:
    assert run(settings(tmp_path)) == "feed status=blocked_url"
    # The lock is released after a run.
    assert run(settings(tmp_path)) == "feed status=blocked_url"


def test_does_not_overlap(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    with (tmp_path / "data" / "job.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        assert run(settings(tmp_path)) == "job status=skipped reason=already_running"
