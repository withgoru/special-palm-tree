"""One run of feed collection. Logs carry counts and status codes only."""

from core.feed import FeedError, parse_feed
from core.fetch import Fetch


async def collect(url: str, fetch: Fetch) -> str:
    try:
        data = await fetch(url)
        items = parse_feed(data)
    except FeedError as error:
        return f"feed status={error.code}"
    except Exception as error:
        # The message may contain the URL, so log the type name only.
        return f"feed status=failed error={type(error).__name__}"
    return f"feed status=ok bytes={len(data)} items={len(items)}"
