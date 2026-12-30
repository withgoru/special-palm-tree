"""The page relay of the reader: its limits and what may be passed on.

The server does not read the page. The browser extracts the text (frontend
src/lib/reader/).
"""

import re

from core.auth import DAY
from core.subscribe import looks_like_html

# Outgoing traffic is free up to 1 GB a month only (design.md 6).
READS_PER_HOUR = 60
READS_PER_DAY = 100
READS_PER_DAY_TOTAL = 300
READS_AT_ONCE = 4  # and one for each user
HOUR = 60 * 60
WINDOW = DAY

_HTML_TYPES = ("text/html", "application/xhtml+xml")
_CHARSET = re.compile(r"""charset\s*=\s*(?:"([^"]*)"|([^\s;]*))""", re.IGNORECASE)
_NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")


def is_html(content_type: str | None, body: bytes) -> bool:
    """By the header, or by the start of the body if there is none."""
    if content_type is None:
        return looks_like_html(body)
    return content_type.split(";", 1)[0].strip().lower() in _HTML_TYPES


def relay_type(content_type: str | None) -> str:
    """The Content-Type of the relayed bytes: always text, never markup.

    The charset of the page is kept if it is a plain name.
    """
    found = _CHARSET.search(content_type or "")
    name = (found[1] or found[2] or "") if found else ""
    return f"text/plain; charset={name}" if _NAME.fullmatch(name) else "text/plain"
