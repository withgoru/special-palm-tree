"""/api/me: the signed-in user."""

from fastapi import APIRouter, Response

from adapters.auth_store import delete_user_sessions
from api.deps import SESSION_COOKIE, CurrentUser, Db

router = APIRouter(prefix="/api/me")


@router.get("")
def me(user: CurrentUser) -> dict[str, str]:
    return {
        "email": user.email,
        "locale": user.locale,
        "webhook_status": user.webhook_status,
    }


@router.post("/logout-all")
def logout_all(response: Response, user: CurrentUser, con: Db) -> dict[str, str]:
    delete_user_sessions(con, user.id)
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
    return {"status": "ok"}
