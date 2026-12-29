"""Settings from environment variables. None of these are secrets."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    database_path: Path
    feed_url: str
    # The service's own domain, which is never fetched. Empty only for local runs.
    service_domain: str


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    return Settings(
        database_path=Path(env.get("DATABASE_PATH") or _BACKEND / "data" / "app.db"),
        feed_url=env.get("FEED_URL") or "https://github.blog/feed/",
        service_domain=env.get("SERVICE_DOMAIN", ""),
    )
