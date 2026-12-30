"""Login rules: input normalisation, hashes, send limits and mail text."""

import hashlib
import hmac
import re
import secrets
import unicodedata
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Literal

CODE_TTL = 10 * 60
MAX_ATTEMPTS = 5
SESSION_TTL = 30 * 24 * 60 * 60
MAX_USERS = 10

MINUTE = 60
HOUR = 60 * 60
DAY = 24 * HOUR
IP_PER_HOUR = 3
EMAIL_PER_DAY = 5
TOTAL_PER_DAY = 50
# The part of TOTAL_PER_DAY that addresses without an account cannot use.
RESERVED_FOR_USERS = 20

Locale = Literal["ko", "en"]

# Typed to delete an account. The screen shows the one of its language, which need
# not be the account's, so either is taken. Same as delete_phrase in
# frontend/messages.
DELETE_PHRASES: dict[Locale, str] = {"en": "delete my account", "ko": "계정 삭제"}

_EMAIL = re.compile(r"[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")
_CODE = re.compile(r"[0-9]{6}")
# secrets.token_urlsafe(32)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class SendCounts:
    """Mails already sent. Requests that sent nothing are not counted."""

    email_last_minute: int
    email_last_day: int
    total_last_day: int


def normalize_email(value: str) -> str | None:
    email = value.strip().lower()
    return email if len(email) <= 254 and _EMAIL.fullmatch(email) else None


def normalize_locale(value: str | None) -> Locale:
    return "ko" if value == "ko" else "en"


def normalize_signup_mode(value: str) -> Literal["invite", "open"]:
    return "open" if value == "open" else "invite"


def is_delete_phrase(value: str) -> bool:
    typed = unicodedata.normalize("NFC", value).strip().casefold()
    return typed in DELETE_PHRASES.values()


def is_code(value: str) -> bool:
    return _CODE.fullmatch(value) is not None


def is_token(value: str) -> bool:
    return _TOKEN.fullmatch(value) is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def token_hash(token: str) -> str:
    """For random 32-byte tokens only, which need no key."""
    return hashlib.sha256(token.encode()).hexdigest()


def keyed_hash(secret: str, purpose: str, *values: str) -> str:
    message = "\0".join((purpose, *values)).encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def reader_account(secret: str, user_id: int, created_at: int) -> str:
    """Tells accounts apart on a device without giving out the id. The time of creation
    keeps it from coming back if a restore hands out the id again."""
    return keyed_hash(secret, "reader-account", str(user_id), str(created_at))


def ip_bucket(host: str) -> str:
    """The unit of the IP limit: an IPv4 address, or an IPv6 /64."""
    try:
        address = ip_address(host.partition("%")[0])
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped is None:
            return str(ip_network((address, 64), strict=False))
        return str(address.ipv4_mapped)
    return str(address)


def may_send(counts: SendCounts, *, has_account: bool) -> bool:
    total = TOTAL_PER_DAY if has_account else TOTAL_PER_DAY - RESERVED_FOR_USERS
    return (
        counts.email_last_minute == 0
        and counts.email_last_day < EMAIL_PER_DAY
        and counts.total_last_day < total
    )


def login_mail(code: str, locale: Locale) -> tuple[str, str]:
    """Subject and plain text body."""
    minutes = CODE_TTL // MINUTE
    if locale == "ko":
        return (
            f"로그인 코드 {code}",
            f"로그인 코드: {code}\n\n{minutes}분 안에 입력해 주세요. "
            "요청한 적이 없다면 이 메일은 무시해 주세요.\n",
        )
    return (
        f"Your login code is {code}",
        f"Your login code: {code}\n\nIt expires in {minutes} minutes. "
        "If you did not ask for it, ignore this mail.\n",
    )
