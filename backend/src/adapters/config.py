"""Settings from environment variables. Secrets are kept out of repr()."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]
# A shorter HMAC secret is treated as unset.
MIN_AUTH_SECRET = 32


@dataclass(frozen=True)
class Settings:
    database_path: Path
    feed_url: str
    # The service's own domain, which is never fetched. Empty only for local runs.
    service_domain: str
    signup_mode: str = "invite"
    mail_from: str = ""
    # Local runs only: print login codes instead of mailing them.
    mail_console: bool = False
    auth_secret: str = field(default="", repr=False)
    resend_api_key: str = field(default="", repr=False)
    turnstile_secret: str = field(default="", repr=False)


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    service_domain = env.get("SERVICE_DOMAIN", "")
    auth_secret = env.get("AUTH_SECRET", "")
    return Settings(
        database_path=Path(env.get("DATABASE_PATH") or _BACKEND / "data" / "app.db"),
        feed_url=env.get("FEED_URL") or "https://github.blog/feed/",
        service_domain=service_domain,
        signup_mode=env.get("SIGNUP_MODE", ""),
        mail_from=env.get("MAIL_FROM", ""),
        # Ignored on a server, which always has a domain.
        mail_console=env.get("MAIL_CONSOLE") == "1" and not service_domain,
        auth_secret=auth_secret if len(auth_secret) >= MIN_AUTH_SECRET else "",
        resend_api_key=env.get("RESEND_API_KEY", ""),
        turnstile_secret=env.get("TURNSTILE_SECRET_KEY", ""),
    )
