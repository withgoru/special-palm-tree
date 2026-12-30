"""Turnstile, Resend and Discord webhooks: fixed hosts, so no SSRF-safe GET."""

import asyncio
import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import urlencode

import httpcore

from core.auth import Locale, login_mail
from core.webhook import check_message, is_webhook_url

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
RESEND_URL = "https://api.resend.com/emails"
TIMEOUT_SECONDS = 10.0
_MAX_RESPONSE = 64_000

# Loading the trust store blocks the event loop, so it is done once.
_SSL_CONTEXT = ssl.create_default_context()

# (url, headers, body) -> (status, body). Redirects are not followed.
Post = Callable[[str, dict[str, str], bytes], Awaitable[tuple[int, bytes]]]


class ServiceError(Exception):
    """The message is a classification code, safe to log."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes
    retry_after: str | None = None


# (url, body) -> the reply to a JSON POST. Redirects are not followed.
Deliver = Callable[[str, bytes], Awaitable[Reply]]


async def _request(
    url: str, headers: dict[str, str], body: bytes, limit: int = _MAX_RESPONSE
) -> Reply:
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with httpcore.AsyncConnectionPool(ssl_context=_SSL_CONTEXT) as pool:
                async with pool.stream(
                    "POST",
                    url,
                    headers={"User-Agent": "special-palm-tree", **headers},
                    content=body,
                ) as response:
                    data = bytearray()
                    async for chunk in response.aiter_stream():
                        data += chunk
                        if len(data) > limit:
                            raise ServiceError("too_large")
                    wait = next(
                        (
                            value.decode("ascii", "replace")
                            for name, value in response.headers
                            if name.lower() == b"retry-after"
                        ),
                        None,
                    )
                    return Reply(response.status, bytes(data), wait)
    except TimeoutError as error:
        raise ServiceError("timeout") from error
    except (httpcore.NetworkError, httpcore.ProtocolError) as error:
        raise ServiceError("network") from error
    except httpcore.TimeoutException as error:
        raise ServiceError("timeout") from error


async def post(url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
    reply = await _request(url, headers, body)
    return reply.status, reply.body


async def post_message(url: str, body: bytes) -> Reply:
    # The reply echoes the whole message. Failing on its size would send it again.
    headers = {"Content-Type": "application/json"}
    return await _request(url, headers, body, limit=256_000)


async def verify_turnstile(send: Post, secret: str, token: str, ip: str) -> bool:
    """False for a rejected token. ServiceError if there was no verdict."""
    form = {"secret": secret, "response": token, "remoteip": ip}
    status, body = await send(
        SITEVERIFY_URL,
        {"Content-Type": "application/x-www-form-urlencoded"},
        urlencode(form, errors="replace").encode(),
    )
    if status != 200:
        raise ServiceError(f"http_{status}")
    try:
        result: object = json.loads(body)
    except ValueError as error:
        raise ServiceError("bad_response") from error
    return (
        isinstance(result, dict)
        and cast("dict[str, Any]", result).get("success") is True
    )


async def send_login_mail(
    send: Post, api_key: str, sender: str, to: str, code: str, locale: Locale
) -> None:
    subject, text = login_mail(code, locale)
    message = {"from": sender, "to": [to], "subject": subject, "text": text}
    status, _ = await send(
        RESEND_URL,
        {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json.dumps(message).encode(),
    )
    if not 200 <= status < 300:
        raise ServiceError(f"http_{status}")


async def send_webhook_check(send: Post, url: str, locale: Locale) -> int:
    """Post the test message and return the status. The address is never logged."""
    # Whatever the caller did, only a Discord webhook is ever requested.
    if not is_webhook_url(url):
        raise ServiceError("blocked_url")
    status, _ = await send(
        url, {"Content-Type": "application/json"}, check_message(locale)
    )
    return status


async def send_webhook_message(send: Deliver, url: str, body: bytes) -> Reply:
    """Post a message of new items. The address is never logged."""
    if not is_webhook_url(url):
        raise ServiceError("blocked_url")
    # Without wait, Discord may accept a message and then drop it without an error.
    return await send(f"{url}?wait=true", body)
