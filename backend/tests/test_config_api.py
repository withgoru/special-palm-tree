from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adapters.config import load_settings
from api.app import create_app


@pytest.mark.parametrize(
    ("value", "served"),
    [
        ("GTM-AB12CD3", "GTM-AB12CD3"),
        (None, None),
        ("", None),
        ("GTM-", None),
        ("gtm-ab12", None),
        ("G-AB12CD3", None),
        ("GTM-AB12 ", None),
        ("GTM-AB12\n", None),
        ('GTM-A"><script>', None),
    ],
)
def test_config_serves_only_a_well_formed_id(
    tmp_path: Path, value: str | None, served: str | None
) -> None:
    env = {"DATABASE_PATH": str(tmp_path / "app.db")}
    if value is not None:
        env["GTM_ID"] = value

    response = TestClient(create_app(load_settings(env))).get("/api/config")

    assert (response.status_code, response.json()) == (200, {"gtm_id": served})
