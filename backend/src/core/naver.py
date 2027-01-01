"""Naver addresses. Only a blog's RSS is read, never a page (issue #92)."""

import re
from urllib.parse import parse_qs, urlsplit

RSS_HOST = "rss.blog.naver.com"
_BLOG_HOSTS = ("blog.naver.com", "m.blog.naver.com")
_ID = re.compile(r"[A-Za-z0-9_-]{1,50}")
_NUMBER = re.compile(r"[0-9]{1,20}")
_POST_VIEW = ("/PostView.naver", "/PostView.nhn")


def is_naver(host: str) -> bool:
    host = host.rstrip(".").lower()
    return host == "naver.com" or host.endswith(".naver.com")


def blog_post(url: str) -> tuple[str, str] | None:
    """The blog and the number of the post that url shows, else None."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        query = parse_qs(parts.query)
    except ValueError:
        return None
    if host not in _BLOG_HOSTS:
        return None
    segments = parts.path.strip("/").split("/")
    number = query.get("logNo", [""])[0]
    if parts.path in _POST_VIEW:
        blog = query.get("blogId", [""])[0]
    elif len(segments) == 2:
        blog, number = segments
    else:
        # An older form: /{blog}?Redirect=Log&logNo={number}
        blog = segments[0]
    if _ID.fullmatch(blog) and _NUMBER.fullmatch(number):
        return blog, number
    return None


def post_url(blog: str, number: str) -> str:
    """The one form under which a post is stored."""
    return f"https://blog.naver.com/{blog}/{number}"


def rss_url(blog: str) -> str:
    return f"https://{RSS_HOST}/{blog}.xml"
