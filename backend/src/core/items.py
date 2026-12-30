"""Which items of a feed are stored, and how they are told apart."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from core.feed import FeedItem
from core.text import html_to_text

# Items of a first collection that are stored with their content.
FIRST_ITEMS = 50
MAX_URL = 2000
MAX_TITLE = 500
MAX_SUMMARY = 1000


@dataclass(frozen=True)
class Row:
    """An item to store. Only dedupe_key is set for one kept without content."""

    dedupe_key: str
    url: str = ""
    title: str = ""
    summary: str = ""
    published_at: int | None = None


def parse_date(value: str) -> int | None:
    """Unix seconds of an RFC 822 or ISO 8601 date. No time zone means UTC."""
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            moment = parse(value)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            seconds = int(moment.timestamp())
        except ValueError, TypeError, OverflowError:
            continue
        return seconds if seconds >= 0 else None
    return None


def dedupe_key(item: FeedItem) -> str:
    """Hash of the guid, else the link, else the title and date (design.md 3)."""
    value = item.guid or item.link or f"{item.title}\0{item.published}"
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def _web_url(link: str, base: str) -> str:
    if not link:
        return ""
    try:
        url = urljoin(base, link)
        scheme = urlsplit(url).scheme
    except ValueError:
        return ""
    return url if scheme in ("http", "https") and len(url) <= MAX_URL else ""


def clean_title(title: str, is_html: bool = False) -> str:
    text = html_to_text(title) if is_html else " ".join(title.split())
    return text[:MAX_TITLE]


def _row(key: str, item: FeedItem, published: int | None, feed_url: str) -> Row:
    try:
        return Row(
            key,
            _web_url(item.link, feed_url),
            clean_title(item.title, item.title_is_html),
            html_to_text(item.summary)[:MAX_SUMMARY],
            published,
        )
    except Exception:
        # One unreadable item must not fail the feed. It counts as seen.
        return Row(key)


def first_rows(items: list[FeedItem], feed_url: str) -> list[Row]:
    """Rows of a first collection, oldest first so that ids follow recency.

    The FIRST_ITEMS most recent keep their content. "Recent" is by date if every
    item has one, else the order in the feed.
    """
    unique: dict[str, FeedItem] = {}
    for item in items:
        unique.setdefault(dedupe_key(item), item)
    dated = [(key, item, parse_date(item.published)) for key, item in unique.items()]
    if all(published is not None for _, _, published in dated):
        dated.sort(key=lambda entry: entry[2] or 0, reverse=True)
    rows = [
        _row(key, item, published, feed_url)
        for key, item, published in dated[:FIRST_ITEMS]
    ]
    rows += [Row(key) for key, _, _ in dated[FIRST_ITEMS:]]
    return rows[::-1]
