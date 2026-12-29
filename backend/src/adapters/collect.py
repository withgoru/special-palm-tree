"""One cron run of each workload. Logs carry counts and status codes only."""

from collections.abc import Callable, Sized

from core.discovery import find_feed_links
from core.feed import FeedError, parse_feed
from core.fetch import Fetch

# Must match the second entry of triggers.crons in wrangler.jsonc. A separate
# trigger gives each workload its own invocation, so its CPU time is readable.
SITE_CRON = "15,45 * * * *"


async def _run(
    kind: str,
    found: str,
    url: str,
    fetch: Fetch,
    parse: Callable[[bytes], Sized],
) -> str:
    try:
        data = await fetch(url)
        results = parse(data)
    except FeedError as error:
        return f"{kind} status={error.code}"
    except Exception as error:
        # The message may contain the URL, so log the type name only.
        return f"{kind} status=failed error={type(error).__name__}"
    return f"{kind} status=ok bytes={len(data)} {found}={len(results)}"


async def collect(url: str, fetch: Fetch) -> str:
    return await _run("feed", "items", url, fetch, parse_feed)


async def discover(url: str, fetch: Fetch) -> str:
    return await _run("site", "feeds", url, fetch, find_feed_links)
