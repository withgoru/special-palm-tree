"""/api/me: the signed-in user, their language and their Discord webhook."""

import logging
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from sqlite3 import Connection
from typing import Annotated, Any

from fastapi import APIRouter, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from adapters.auth_store import delete_account, delete_user_sessions
from adapters.db import connect, write
from adapters.reminder_store import preferences, set_preferences
from adapters.save_key_store import delete_key, key_info, put_key
from adapters.services import ServiceError, send_webhook_check
from adapters.webhook_crypto import decrypt, encrypt
from adapters.webhook_store import (
    remove_webhook,
    reserve_test,
    save_webhook,
    set_locale,
    stored_webhook,
)
from api.deps import SESSION_COOKIE, ApiError, Context, Ctx, CurrentUser, Db
from core.auth import (
    is_delete_phrase,
    new_token,
    normalize_locale,
    reader_account,
    token_hash,
)
from core.reminder import is_time_zone, parse_time, time_text
from core.webhook import MAX_INPUT, is_webhook_url, last4

router = APIRouter(prefix="/api/me")
log = logging.getLogger(__name__)


class NewWebhook(BaseModel):
    url: Annotated[str, Field(max_length=MAX_INPUT)]


class NewLocale(BaseModel):
    locale: Annotated[str, Field(max_length=16)]


class NewReminderTime(BaseModel):
    time: Annotated[str, Field(max_length=5)]
    time_zone: Annotated[str, Field(max_length=64)]


class Deletion(BaseModel):
    confirm: Annotated[str, Field(max_length=64)]


@router.get("")
def me(user: CurrentUser, ctx: Ctx, con: Db) -> dict[str, str | None]:
    value = stored_webhook(con, user.id)
    url = value and decrypt(ctx.settings.webhook_key, user.id, value)
    status = user.webhook_status
    # Saved, but without the key that opens it: nothing is sent, and it is not
    # Discord that refused.
    if status == "ok" and not url:
        status = "unreadable"
    secret = ctx.settings.auth_secret
    reminders = preferences(con, user.id)
    return {
        # For the reader on the device (design.md 4). None without the secret.
        "account": reader_account(secret, user.id, user.created_at) if secret else None,
        "email": user.email,
        "locale": user.locale,
        "webhook_status": status,
        "webhook_last4": last4(url) if url else None,
        "remind_time": time_text(reminders.minute),
        # None: none was set yet.
        "time_zone": reminders.time_zone,
    }


@router.put("/reminder")
def put_reminder(body: NewReminderTime, user: CurrentUser, con: Db) -> dict[str, str]:
    minute = parse_time(body.time)
    if minute is None or not is_time_zone(body.time_zone):
        raise ApiError(400, "invalid_request")
    set_preferences(con, user.id, minute, body.time_zone)
    return {"remind_time": time_text(minute), "time_zone": body.time_zone}


@router.put("/locale")
def put_locale(body: NewLocale, user: CurrentUser, con: Db) -> dict[str, str]:
    locale = normalize_locale(body.locale)
    set_locale(con, user.id, locale)
    return {"locale": locale}


def _with_db[T](ctx: Context, work: Callable[[Connection], T]) -> T:
    # A connection per step: no transaction is open while Discord answers.
    with closing(connect(ctx.settings.database_path)) as con:
        return work(con)


@router.put("/webhook")
async def put_webhook(body: NewWebhook, user: CurrentUser, ctx: Ctx) -> dict[str, str]:
    """Save the address only after a test message reached it."""
    url = body.url.strip()
    if not is_webhook_url(url):
        raise ApiError(400, "invalid_webhook_url")
    key = ctx.settings.webhook_key
    if not key:
        raise ApiError(503, "unavailable")

    def reserve(con: Connection) -> tuple[bool, str | None]:
        return reserve_test(con, user.id, ctx.now()), stored_webhook(con, user.id)

    allowed, previous = await run_in_threadpool(_with_db, ctx, reserve)
    if not allowed:
        raise ApiError(429, "rate_limited")
    try:
        status = await send_webhook_check(ctx.post, url, normalize_locale(user.locale))
    except ServiceError as error:
        log.warning("webhook test status=failed reason=%s", error)
        raise ApiError(502, "discord_unavailable") from None
    except Exception as error:
        # The type only: a message or traceback could quote the address.
        log.error("webhook test status=failed reason=%s", type(error).__name__)
        raise ApiError(502, "discord_unavailable") from None
    if not 200 <= status < 300:
        log.warning("webhook test status=failed reason=http_%s", status)
        if status == 429 or status >= 500:
            raise ApiError(502, "discord_unavailable")
        raise ApiError(422, "webhook_rejected")
    value = encrypt(key, user.id, url)
    saved = await run_in_threadpool(
        _with_db, ctx, lambda con: save_webhook(con, user.id, value, previous)
    )
    if not saved:
        raise ApiError(409, "webhook_changed")
    return {"webhook_status": "ok", "webhook_last4": last4(url)}


@router.delete("/webhook")
def delete_webhook(user: CurrentUser, con: Db) -> dict[str, str]:
    remove_webhook(con, user.id)
    return {"status": "ok"}


@router.get("/save-key")
def get_save_key(user: CurrentUser, ctx: Ctx, con: Db) -> dict[str, Any]:
    info = key_info(con, user.id)
    return {
        "key": None if info is None else asdict(info),
        # The Owner's ready-made Shortcut, if one is set.
        "shortcut_url": ctx.settings.shortcut_url or None,
    }


@router.post("/save-key", status_code=201)
def new_save_key(user: CurrentUser, ctx: Ctx, con: Db) -> dict[str, str | int]:
    """The only time the key is shown. A previous one stops working."""
    key = new_token()
    now = ctx.now()
    put_key(con, user.id, token_hash(key), now)
    return {"secret": key, "created_at": now}


@router.delete("/save-key")
def delete_save_key(user: CurrentUser, con: Db) -> dict[str, str]:
    delete_key(con, user.id)
    return {"status": "ok"}


@router.post("/logout-all")
def logout_all(response: Response, user: CurrentUser, con: Db) -> dict[str, str]:
    # A stolen session could have made a save key: it goes too. A plain log out
    # keeps it, so that the Shortcut goes on working.
    with write(con):
        delete_user_sessions(con, user.id)
        delete_key(con, user.id)
    _end_session(response)
    return {"status": "ok"}


def _end_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")


@router.delete("")
def delete_me(
    body: Deletion, response: Response, user: CurrentUser, ctx: Ctx, con: Db
) -> dict[str, str]:
    if not is_delete_phrase(body.confirm):
        raise ApiError(400, "confirmation_mismatch")
    delete_account(con, user.id, ctx.now())
    _end_session(response)
    return {"status": "ok"}
