"""What is sent to Discord, and when a failed send is tried again (design.md 4)."""

import json
import math
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import quote, urlsplit, urlunsplit

from core.auth import DAY, Locale
from core.reminder import MAX_MEMO

# Items in one message, one embed each.
BATCH = 5
MESSAGES_PER_RUN = 2
MAX_ATTEMPTS = 5
# Attempts after which an item is sent alone: one that Discord refuses must not take
# the others of its message down with it.
ALONE_AFTER = 2
MAX_TITLE = 200
MAX_SUMMARY = 300
# What is left of the description in a reminder with a memo, so that BATCH embeds
# stay below the limit of a message.
_SUMMARY_BY_MEMO = 150
# Discord's own limits. A message holds at most 6000 characters in all embeds, and
# BATCH embeds of the largest size stay below it.
_EMBED_TITLE = 256
_EMBED_URL = 2048
_FOOTER = 100
# Used when a 429 names no wait.
_DEFAULT_WAIT = 60

_MARKDOWN = str.maketrans({char: f"\\{char}" for char in "\\`*_~|<>[]()#-"})
_URL_SAFE = ":/?#[]@!$&'()*+,;=%-._~"


@dataclass(frozen=True)
class Post:
    url: str
    title: str
    summary: str
    source: str  # the name of the feed; empty for a saved URL
    saved: bool = False  # a saved URL: labelled as one
    reminder: bool = False  # sent again on the date the user chose
    memo: str = ""  # of a reminder


def _clip(text: str, limit: int) -> str:
    """At most `limit` UTF-16 units, so that no way of counting is over."""
    data = text.encode("utf-16-le", errors="replace")[: 2 * limit]
    return data.decode("utf-16-le", errors="ignore")


def _markdown(text: str, length: int, limit: int) -> str:
    """Escaped, so that a title cannot pose as a link or change the layout."""
    escaped = _clip(_clip(text, length).translate(_MARKDOWN), limit)
    # A cut between a backslash and its character would escape what follows.
    if (len(escaped) - len(escaped.rstrip("\\"))) % 2:
        escaped = escaped[:-1]
    return escaped


def _link(url: str) -> str:
    """An address Discord accepts, else empty: one bad URL refuses the message."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii")
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or "." not in host:
        return ""
    if not all(char.isalnum() or char in "-._" for char in host):
        return ""
    netloc = host if port is None else f"{host}:{port}"
    rest = [
        quote(part, safe=_URL_SAFE, errors="replace")
        for part in (parts.path, parts.query, parts.fragment)
    ]
    link = urlunsplit((parts.scheme, netloc, *rest))
    return link if len(link) <= _EMBED_URL else ""


def _embed(post: Post, locale: Locale) -> dict[str, Any]:
    untitled = "제목 없음" if locale == "ko" else "Untitled"
    embed: dict[str, Any] = {
        "title": _markdown(post.title.strip() or untitled, MAX_TITLE, _EMBED_TITLE)
    }
    if link := _link(post.url):
        embed["url"] = link
    memo = _markdown(post.memo.strip(), MAX_MEMO, 2 * MAX_MEMO)
    length = _SUMMARY_BY_MEMO if memo else MAX_SUMMARY
    summary = _markdown(post.summary.strip(), length, 2 * length)
    if description := "\n\n".join(part for part in (memo, summary) if part):
        embed["description"] = description
    source = post.source.strip()
    if post.reminder:
        source = "알림" if locale == "ko" else "Reminder"
    elif post.saved:
        source = "저장" if locale == "ko" else "Saved"
    if source:
        embed["footer"] = {"text": _clip(source, _FOOTER)}
    return embed


def message(posts: list[Post], locale: Locale) -> bytes:
    """The body of one send. It pings nobody."""
    body: dict[str, Any] = {
        "embeds": [_embed(post, locale) for post in posts[:BATCH]],
        "allowed_mentions": {"parse": []},
    }
    return json.dumps(body).encode()


def retry_delay(attempts: int) -> int:
    """Seconds after the nth failed attempt: 1, 2, 4, 8 minutes."""
    return 60 << (min(attempts, MAX_ATTEMPTS) - 1)


def _seconds(value: object) -> float:
    if not isinstance(value, (str, int, float)):
        return 0
    try:
        seconds = float(value)
    except ValueError, OverflowError:
        return 0
    return seconds if math.isfinite(seconds) and seconds > 0 else 0


def rate_limit_wait(header: str | None, body: bytes) -> int:
    """How long a 429 asks to wait: the longer of its header and body."""
    try:
        data: object = json.loads(body)
    except ValueError, RecursionError:
        data = None
    stated = (
        cast("dict[str, object]", data).get("retry_after")
        if isinstance(data, dict)
        else None
    )
    wait = max(_seconds(header), _seconds(stated))
    return math.ceil(min(wait, DAY)) if wait else _DEFAULT_WAIT
