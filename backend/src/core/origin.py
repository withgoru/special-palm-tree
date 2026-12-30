"""Which Origin may change state."""

from urllib.parse import urlsplit


def is_own_origin(origin: str | None, service_domain: str) -> bool:
    if not origin:
        return False
    domain = service_domain.strip().lower().rstrip(".")
    if domain:
        return origin == f"https://{domain}"
    # No domain means a local run, on any port.
    parts = urlsplit(origin)
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")
