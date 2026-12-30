import pytest

from adapters.config import load_settings
from core.auth import (
    SendCounts,
    ip_bucket,
    keyed_hash,
    login_mail,
    may_send,
    new_code,
    new_token,
    normalize_email,
    normalize_locale,
    normalize_signup_mode,
)
from core.origin import is_own_origin


def test_email_is_normalised() -> None:
    assert normalize_email("  A.B+c@Example.COM ") == "a.b+c@example.com"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "a",
        "a@b",
        "a@b.com,c@d.com",
        "a b@c.com",
        "a@b.com\nx",
        "<a@b.com>",
        "é@b.c",
    ],
)
def test_bad_email(value: str) -> None:
    assert normalize_email(value) is None


def test_defaults_for_unknown_values() -> None:
    assert [normalize_locale(v) for v in ("ko", "en", "fr", None)] == [
        "ko",
        "en",
        "en",
        "en",
    ]
    assert [normalize_signup_mode(v) for v in ("open", "invite", "", "OPEN")] == [
        "open",
        "invite",
        "invite",
        "invite",
    ]


def test_ip_bucket() -> None:
    assert ip_bucket("203.0.113.7") == "203.0.113.7"
    assert ip_bucket("::ffff:203.0.113.7") == "203.0.113.7"
    assert ip_bucket("2001:db8:1:2:3::1") == ip_bucket("2001:db8:1:2:ffff::9")
    assert ip_bucket("2001:db8:1:2::1") != ip_bucket("2001:db8:1:3::1")
    assert ip_bucket("") == "unknown"


@pytest.mark.parametrize(
    ("minute", "day", "total", "has_account", "expected"),
    [
        (0, 0, 0, False, True),
        (1, 1, 1, True, False),
        (0, 4, 4, True, True),
        (0, 5, 5, True, False),
        (0, 0, 29, False, True),
        (0, 0, 30, False, False),
        (0, 0, 49, True, True),
        (0, 0, 50, True, False),
    ],
)
def test_send_limits(
    minute: int, day: int, total: int, has_account: bool, expected: bool
) -> None:
    counts = SendCounts(minute, day, total)
    assert may_send(counts, has_account=has_account) is expected


def test_randomness_and_hashes() -> None:
    assert len(new_code()) == 6 and new_code().isdigit()
    assert new_token() != new_token()
    assert keyed_hash("s", "email", "a") != keyed_hash("s", "ip", "a")
    assert keyed_hash("s", "email", "a") != keyed_hash("t", "email", "a")


def test_mail_languages() -> None:
    assert "로그인 코드: 012345" in login_mail("012345", "ko")[1]
    assert "Your login code: 012345" in login_mail("012345", "en")[1]


def test_origin() -> None:
    assert is_own_origin("https://app.example", "App.Example")
    for origin in (None, "null", "http://app.example", "https://app.example.evil"):
        assert not is_own_origin(origin, "app.example")
    assert not is_own_origin("http://localhost:5173", "app.example")
    assert is_own_origin("http://localhost:5173", "")
    assert not is_own_origin("http://localhost.evil.example", "")


def test_secrets_settings() -> None:
    settings = load_settings({"AUTH_SECRET": "short", "MAIL_CONSOLE": "1"})
    assert settings.auth_secret == ""
    assert settings.mail_console
    served = load_settings({"SERVICE_DOMAIN": "app.example", "MAIL_CONSOLE": "1"})
    assert not served.mail_console
    secret = "x" * 32
    assert secret not in repr(load_settings({"AUTH_SECRET": secret}))
