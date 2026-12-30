"""/api/auth: request a code, verify it, log out."""

import logging
from contextlib import closing
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from adapters.auth_store import (
    InvalidCode,
    SignupClosed,
    delete_session,
    log_in,
    record_request,
)
from adapters.db import connect
from adapters.services import ServiceError, send_login_mail, verify_turnstile
from api.deps import (
    CHALLENGE_COOKIE,
    SESSION_COOKIE,
    ApiError,
    Context,
    Ctx,
    Db,
)
from core.auth import (
    CODE_TTL,
    SESSION_TTL,
    Locale,
    ip_bucket,
    is_code,
    is_token,
    keyed_hash,
    new_code,
    new_token,
    normalize_email,
    normalize_locale,
    normalize_signup_mode,
    token_hash,
)

router = APIRouter(prefix="/api/auth")
log = logging.getLogger(__name__)

Email = Annotated[str, Field(max_length=320)]


class CodeRequest(BaseModel):
    email: Email
    turnstile_token: Annotated[str, Field(min_length=1, max_length=2048)]
    locale: str | None = None


class CodeCheck(BaseModel):
    email: Email
    code: Annotated[str, Field(max_length=16)]
    # A choice made on the screen: the account takes it over.
    locale: str | None = None
    # The language the screen was in: used only for a new account.
    shown_locale: str | None = None


def _set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name, value, max_age=max_age, secure=True, httponly=True, samesite="lax"
    )


def _clear_cookie(response: Response, name: str) -> None:
    response.delete_cookie(name, secure=True, httponly=True, samesite="lax")


def _signup_open(ctx: Context) -> bool:
    return normalize_signup_mode(ctx.settings.signup_mode) == "open"


def _record(ctx: Context, email: str, ip: str, challenge: str, code: str) -> bool:
    secret = ctx.settings.auth_secret
    challenge_hash = token_hash(challenge)
    with closing(connect(ctx.settings.database_path)) as con:
        return record_request(
            con,
            now=ctx.now(),
            email=email,
            email_hash=keyed_hash(secret, "email", email),
            ip_hash=keyed_hash(secret, "ip", ip_bucket(ip)),
            challenge_hash=challenge_hash,
            code_hash=keyed_hash(secret, "code", challenge_hash, code),
            signup_open=_signup_open(ctx),
        )


async def _issue_code(
    ctx: Context, email: str, ip: str, challenge: str, locale: Locale
) -> None:
    """Runs after the response. Logs carry no address and no code."""
    code = new_code()
    try:
        if not await run_in_threadpool(_record, ctx, email, ip, challenge, code):
            return
        if ctx.settings.mail_console:
            print(f"local login code: {code}", flush=True)
            return
        await send_login_mail(
            ctx.post,
            ctx.settings.resend_api_key,
            ctx.settings.mail_from,
            email,
            code,
            locale,
        )
    except ServiceError as error:
        log.error("auth mail status=failed reason=%s", error)
    except Exception as error:
        # The type only: a message or traceback could quote a value.
        log.error("auth code status=failed reason=%s", type(error).__name__)


@router.post("/request")
async def request_code(
    body: CodeRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    ctx: Ctx,
) -> dict[str, str]:
    settings = ctx.settings
    can_mail = settings.mail_console or (settings.resend_api_key and settings.mail_from)
    if not (settings.auth_secret and settings.turnstile_secret and can_mail):
        raise ApiError(503, "unavailable")
    email = normalize_email(body.email)
    if email is None:
        raise ApiError(400, "invalid_email")
    ip = request.client.host if request.client else ""
    try:
        human = await verify_turnstile(
            ctx.post, settings.turnstile_secret, body.turnstile_token, ip
        )
    except ServiceError as error:
        log.error("auth turnstile status=failed reason=%s", error)
        raise ApiError(503, "unavailable") from error
    if not human:
        raise ApiError(400, "turnstile_failed")
    challenge = request.cookies.get(CHALLENGE_COOKIE, "")
    # Only the format is checked: looking it up would tell who gets codes.
    if not is_token(challenge):
        challenge = new_token()
    _set_cookie(response, CHALLENGE_COOKIE, challenge, CODE_TTL)
    background.add_task(
        _issue_code, ctx, email, ip, challenge, normalize_locale(body.locale)
    )
    return {"status": "ok"}


@router.post("/verify")
def verify_code(
    body: CodeCheck, request: Request, response: Response, ctx: Ctx, con: Db
) -> dict[str, str]:
    secret = ctx.settings.auth_secret
    if not secret:
        raise ApiError(503, "unavailable")
    email = normalize_email(body.email)
    challenge = request.cookies.get(CHALLENGE_COOKIE, "")
    if email is None or not is_token(challenge) or not is_code(body.code):
        raise ApiError(400, "invalid_code")
    challenge_hash = token_hash(challenge)
    token = new_token()
    try:
        log_in(
            con,
            now=ctx.now(),
            email=email,
            email_hash=keyed_hash(secret, "email", email),
            challenge_hash=challenge_hash,
            code_hash=keyed_hash(secret, "code", challenge_hash, body.code),
            session_hash=token_hash(token),
            locale=None if body.locale is None else normalize_locale(body.locale),
            shown_locale=normalize_locale(body.shown_locale),
            signup_open=_signup_open(ctx),
        )
    except InvalidCode as error:
        raise ApiError(400, "invalid_code") from error
    except SignupClosed as error:
        raise ApiError(403, "signup_closed") from error
    _set_cookie(response, SESSION_COOKIE, token, SESSION_TTL)
    _clear_cookie(response, CHALLENGE_COOKIE)
    return {"status": "ok"}


@router.post("/logout")
def logout(request: Request, response: Response, con: Db) -> dict[str, str]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        delete_session(con, token_hash(token))
    _clear_cookie(response, SESSION_COOKIE)
    return {"status": "ok"}
