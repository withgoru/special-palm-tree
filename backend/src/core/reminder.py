"""When the reminder of a link is due, in the time zone of its user (design.md 4).

A reminder is for one day: it is sent from its time on that day. What could not go
out by midnight there (a late time, a run that was skipped, a send to be tried again)
still may for GRACE seconds, and never after that.
"""

import re
from datetime import UTC, date, datetime, time
from functools import cache
from typing import Literal
from zoneinfo import ZoneInfo, available_timezones

MAX_MEMO = 200
DEFAULT_ZONE = "UTC"
# Seconds after the day in which its reminders are not yet given up. Longer than the
# retries of a send (core/delivery.py) take.
GRACE = 30 * 60
# Names of the system's zone data that stand for no place.
_NOT_ZONES = frozenset({"localtime", "Factory"})
# No zone is further ahead of UTC.
_MAX_OFFSET = 14 * 3600

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")

Due = Literal["wait", "due", "over"]


@cache
def _zones() -> frozenset[str]:
    return frozenset(available_timezones()) - _NOT_ZONES


def is_time_zone(name: str) -> bool:
    return name in _zones()


def parse_date(value: str) -> date | None:
    """A date as YYYY-MM-DD, else None."""
    if not _DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parse_time(value: str) -> int | None:
    """Minutes after midnight of HH:MM, else None."""
    match = _TIME.fullmatch(value)
    return None if match is None else int(match[1]) * 60 + int(match[2])


def time_text(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def _zone(name: str | None) -> ZoneInfo:
    # A name that the time zone data no longer has must not stop the job.
    return ZoneInfo(name if name and is_time_zone(name) else DEFAULT_ZONE)


def today(now: int, zone: str | None) -> str:
    return datetime.fromtimestamp(now, _zone(zone)).date().isoformat()


def oldest_open(now: int, zone: str | None) -> str:
    """The earliest date whose reminders are not given up yet."""
    return today(now - GRACE, zone)


def latest_today(now: int) -> str:
    """No zone has a later date than this: later reminders need no look."""
    return datetime.fromtimestamp(now + _MAX_OFFSET, UTC).date().isoformat()


def when(on_date: str, minute: int, zone: str | None, now: int) -> Due:
    """Where now is against a reminder: before its time, while it may be sent, or
    after that.

    A time that a clock change skips is reached an hour later by the clock; one that
    occurs twice is reached the first time.
    """
    current = today(now, zone)
    if on_date > current:
        return "wait"
    if on_date < current:
        # Its time was before that midnight.
        return "over" if on_date < oldest_open(now, zone) else "due"
    moment = datetime.combine(
        date.fromisoformat(on_date), time(minute // 60, minute % 60), _zone(zone)
    )
    return "due" if now >= moment.timestamp() else "wait"
