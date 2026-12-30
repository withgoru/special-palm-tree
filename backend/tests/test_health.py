from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adapters.config import Settings
from adapters.db import connect, migrate
from adapters.feed_store import record_collected
from api.app import create_app

NOW = 1_800_000_000


def client(path: Path) -> TestClient:
    return TestClient(create_app(Settings(path, "example.com"), now=lambda: NOW))


@pytest.mark.parametrize(
    ("age", "status", "body"),
    [
        (0, 200, "ok"),
        (3600, 200, "ok"),
        (3601, 503, "stale"),
        (None, 503, "stale"),
    ],
)
def test_health_follows_last_collection(
    tmp_path: Path, age: int | None, status: int, body: str
) -> None:
    path = tmp_path / "app.db"
    with closing(connect(path)) as con:
        migrate(con)
        if age is not None:
            record_collected(con, NOW - age)

    response = client(path).get("/health")

    assert (response.status_code, response.text) == (status, body)
    assert client(path).head("/health").status_code == status


def test_health_without_a_usable_database(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    path.write_bytes(b"not a database" * 100)

    response = client(path).get("/health")

    assert (response.status_code, response.text) == (503, "stale")
