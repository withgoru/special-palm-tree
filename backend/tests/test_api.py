import pytest
from fastapi.testclient import TestClient

from api.app import app

client = TestClient(app)


def test_ping() -> None:
    response = client.get("/api/ping")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path", ["/docs", "/redoc", "/openapi.json", "/api/docs", "/api/openapi.json"]
)
def test_docs_are_disabled(path: str) -> None:
    assert client.get(path).status_code == 404
