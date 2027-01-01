"""POST /api/shortcut: saves a link for the holder of a save-only key (issue #96).

The one route without the Origin check (api/app.py): it takes no cookie, only
"Authorization: Bearer", which a page of another site cannot send without a CORS
permission that is never given. The answer says nothing about what is already saved.
"""

import json
import logging
import sqlite3
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Request

from adapters.feed_store import Refused
from adapters.save_key_store import KeyOwner, use_key
from api.deps import ApiError, Ctx, Db
from api.items import store_link
from core.auth import Locale, is_token, normalize_locale, token_hash
from core.saved import MAX_SHARED, shared_address

PATH = "/api/shortcut"

router = APIRouter()
log = logging.getLogger(__name__)

# Shown by the Shortcut as a notification.
_MESSAGES: dict[str, dict[Locale, str]] = {
    "ok": {"ko": "담았어요", "en": "Saved"},
    "invalid_request": {"ko": "주소를 찾지 못했어요", "en": "No address found"},
    "blocked_url": {
        "ko": "담을 수 없는 주소예요",
        "en": "This address cannot be saved",
    },
    "save_limit": {
        "ko": "저장이 500개로 가득 찼어요",
        "en": "You have reached 500 saved items",
    },
    "rate_limited": {
        "ko": "너무 많이 담았어요. 잠시 후 다시 해 주세요",
        "en": "Too many saves. Try again later",
    },
}
_MESSAGES["failed"] = {
    "ko": "담지 못했어요. 잠시 후 다시 해 주세요",
    "en": "Could not save. Try again later",
}
# Whose language to use is not known without a key.
_BAD_KEY = "열쇠가 맞지 않아요 · Check the key"
_UNAVAILABLE = "잠시 후 다시 해 주세요 · Try again later"


def key_owner(request: Request, ctx: Ctx, con: Db) -> KeyOwner:
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    key = key.strip()
    owner = None
    # No limit on wrong keys: 32 random bytes cannot be guessed.
    if scheme.lower() == "bearer" and is_token(key):
        try:
            owner = use_key(con, token_hash(key), ctx.now())
        except sqlite3.Error as error:
            log.error("shortcut key status=failed reason=%s", type(error).__name__)
            raise ApiError(503, "unavailable", {"message": _UNAVAILABLE}) from None
    if owner is None:
        raise ApiError(401, "unauthorized", {"message": _BAD_KEY})
    return owner


Owner = Annotated[KeyOwner, Depends(key_owner)]


async def _shared_text(request: Request) -> str:
    """The "url" of the JSON body: what the share sheet gave, or "" for none.

    Read here, so that a malformed body is answered with a message too.
    """
    try:
        body: Any = json.loads(await request.body())
    except ValueError, RecursionError:
        return ""
    if not isinstance(body, dict):
        return ""
    url = cast("dict[str, object]", body).get("url")
    return url if isinstance(url, str) else ""


async def _save(ctx: Ctx, user_id: int, text: str) -> None:
    if not text.strip() or len(text) > MAX_SHARED:
        raise ApiError(400, "invalid_request")
    try:
        await store_link(ctx, user_id, shared_address(text), notify=True, silent=True)
    except Refused as error:
        code = str(error)
        # Already saved reads as saved: the key holder learns nothing.
        if code != "already_saved":
            raise ApiError(429 if code == "rate_limited" else 409, code) from None


@router.post(PATH)
async def save_shared(request: Request, owner: Owner, ctx: Ctx) -> dict[str, str]:
    locale = normalize_locale(owner.locale)

    def failed(status: int, code: str) -> ApiError:
        message = _MESSAGES.get(code, _MESSAGES["failed"])[locale]
        return ApiError(status, code, {"message": message})

    try:
        await _save(ctx, owner.user_id, await _shared_text(request))
    except ApiError as error:
        raise failed(error.status, error.code) from None
    except Exception as error:
        # The type only: a message or traceback could quote the address.
        log.error("shortcut save status=failed reason=%s", type(error).__name__)
        raise failed(500, "failed") from None
    return {"status": "ok", "message": _MESSAGES["ok"][locale]}
