import pytest

from core.auth import DAY
from core.schedule import INTERVAL, is_flood, retry_after_seconds, retry_delay

# Thu, 01 Jan 1970 01:00:00 GMT is 3600.
DATE = "Thu, 01 Jan 1970 01:00:00 GMT"


def test_retry_delay_doubles_up_to_a_day() -> None:
    assert [retry_delay(n) for n in (0, 1, 2)] == [INTERVAL, 2 * INTERVAL, 4 * INTERVAL]
    assert retry_delay(6) == retry_delay(10**9) == DAY


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("120", 120),
        (" 0 ", 0),
        ("9" * 5000, DAY),
        (DATE, 3500),
        ("Fri, 01 Jan 2100 00:00:00 GMT", DAY),
        ("Thu, 01 Jan 1970 00:00:00 GMT", 0),
        ("-5", 0),
        ("\u00b2", 0),
        ("soon", 0),
        (None, 0),
    ],
)
def test_retry_after(value: str | None, seconds: int) -> None:
    assert retry_after_seconds(value, 100) == seconds


def test_flood_limits() -> None:
    assert not is_flood(50, 150)
    assert is_flood(51, 0)
    assert is_flood(1, 200)
    assert not is_flood(0, 200)
