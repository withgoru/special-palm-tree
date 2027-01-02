"""Settings from environment variables. Secrets are kept out of repr()."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from core.auth import normalize_email

_BACKEND = Path(__file__).resolve().parents[2]
# A shorter HMAC secret is treated as unset.
MIN_AUTH_SECRET = 32
# An AES-256 key as hex: openssl rand -hex 32
_WEBHOOK_KEY = re.compile(r"[0-9a-fA-F]{64}")
_GTM_ID = re.compile(r"GTM-[A-Z0-9]+")
# An iCloud share link. It is shown as a link, so nothing else is taken.
_SHORTCUT_URL = re.compile(r"https://www\.icloud\.com/shortcuts/[A-Za-z0-9-]{1,100}/?")


@dataclass(frozen=True)
class Settings:
    database_path: Path
    # The service's own domain, which is never fetched. Empty only for local runs.
    service_domain: str
    signup_mode: str = "invite"
    mail_from: str = ""
    # Local runs only: print login codes instead of mailing them.
    mail_console: bool = False
    # Google Tag Manager container (public). Empty: nothing is measured.
    gtm_id: str = ""
    # The Owner's ready-made Shortcut (docs/operations.md). Empty: no link is shown.
    shortcut_url: str = ""
    # The account that sees the invite list (api/invites.py). Empty: nobody does.
    owner_email: str = field(default="", repr=False)
    auth_secret: str = field(default="", repr=False)
    resend_api_key: str = field(default="", repr=False)
    turnstile_secret: str = field(default="", repr=False)
    # Empty: no webhook can be saved or read.
    webhook_key: bytes = field(default=b"", repr=False)


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    service_domain = env.get("SERVICE_DOMAIN", "")
    auth_secret = env.get("AUTH_SECRET", "")
    webhook_key = env.get("WEBHOOK_KEY", "")
    gtm_id = env.get("GTM_ID", "")
    shortcut_url = env.get("SHORTCUT_URL", "").strip()
    return Settings(
        database_path=Path(env.get("DATABASE_PATH") or _BACKEND / "data" / "app.db"),
        service_domain=service_domain,
        signup_mode=env.get("SIGNUP_MODE", ""),
        mail_from=env.get("MAIL_FROM", ""),
        # Ignored on a server, which always has a domain.
        mail_console=env.get("MAIL_CONSOLE") == "1" and not service_domain,
        gtm_id=gtm_id if _GTM_ID.fullmatch(gtm_id) else "",
        shortcut_url=shortcut_url if _SHORTCUT_URL.fullmatch(shortcut_url) else "",
        owner_email=normalize_email(env.get("OWNER_EMAIL", "")) or "",
        auth_secret=auth_secret if len(auth_secret) >= MIN_AUTH_SECRET else "",
        resend_api_key=env.get("RESEND_API_KEY", ""),
        turnstile_secret=env.get("TURNSTILE_SECRET_KEY", ""),
        webhook_key=(
            bytes.fromhex(webhook_key) if _WEBHOOK_KEY.fullmatch(webhook_key) else b""
        ),
    )
