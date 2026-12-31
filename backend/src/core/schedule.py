"""When a feed is fetched again, and when it is stopped (design.md 4)."""

from email.utils import parsedate_to_datetime

from core.auth import DAY

INTERVAL = 30 * 60
# A first collection that dies this often without a reason is marked as an error.
MAX_CRASHES = 3
# Consecutive failures after which a collected feed is marked as an error.
MAX_FAILURES = 10
# More new items than these stop the feed.
MAX_NEW_AT_ONCE = 50
MAX_NEW_PER_DAY = 200
# A post dated longer ago than this is listed but not sent (issue #86).
MAX_SENT_AGE = 7 * DAY


def retry_delay(failures: int) -> int:
    """Seconds until the next attempt, doubling after each earlier failure."""
    # The exponent is bounded: the count itself grows without limit.
    return min(INTERVAL << min(failures, 10), DAY)


def retry_after_seconds(value: str | None, now: int) -> int:
    """A Retry-After header (seconds or an HTTP date), at most a day. Else 0."""
    value = (value or "").strip()
    if value.isascii() and value.isdigit():
        # int() refuses extremely long input.
        return min(int(value), DAY) if len(value) <= 9 else DAY
    try:
        moment = parsedate_to_datetime(value)
        # A date without a zone is not an HTTP date.
        if moment.tzinfo is None:
            return 0
        seconds = int(moment.timestamp()) - now
    except ValueError, TypeError, OverflowError:
        return 0
    return max(0, min(seconds, DAY))


def is_flood(new: int, earlier_today: int) -> bool:
    """Whether this many new items, after those of the last day, stop a feed."""
    return new > MAX_NEW_AT_ONCE or earlier_today + new > MAX_NEW_PER_DAY
