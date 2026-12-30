"""Discord webhook rules: which address is accepted and what the test message says."""

import json
import re

from core.auth import HOUR, Locale

TESTS_PER_HOUR = 5
TEST_WINDOW = HOUR
# Longer than any accepted address, so that stray spaces can be stripped first.
MAX_INPUT = 500

# The whole address, matched as text: no URL parser can read it differently. It rules
# out other hosts and schemes, ports, user info, queries, fragments and extra paths.
_URL = re.compile(
    r"https://discord\.com/api/webhooks/[0-9]{1,20}/[A-Za-z0-9_-]{20,200}"
)


def is_webhook_url(url: str) -> bool:
    return _URL.fullmatch(url) is not None


def last4(url: str) -> str:
    """The only part of the address that is shown again."""
    return url[-4:]


def check_message(locale: Locale) -> bytes:
    """The body of the test send. It pings nobody."""
    content = (
        "special-palm-tree 연결을 확인했습니다. 새 글이 이 채널로 옵니다."
        if locale == "ko"
        else "special-palm-tree is connected. New posts will arrive in this channel."
    )
    return json.dumps({"content": content, "allowed_mentions": {"parse": []}}).encode()
