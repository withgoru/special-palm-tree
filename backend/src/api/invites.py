"""/api/invites: the Owner's list of who may sign up (issue #123).

The Owner is the account whose address is the OWNER_EMAIL setting. For anyone else
these routes do not exist.
"""

from dataclasses import asdict
from sqlite3 import Connection
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from adapters.auth_store import User
from adapters.invite_store import account_count, add_invite, invites, remove_invite
from api.deps import ApiError, Ctx, CurrentUser, Db
from core.auth import MAX_USERS, normalize_email

router = APIRouter(prefix="/api/invites")


# In the body, not the path: paths end up in logs.
class Address(BaseModel):
    email: Annotated[str, Field(max_length=320)]


def owner(user: CurrentUser, ctx: Ctx) -> User:
    if not ctx.settings.owner_email or user.email != ctx.settings.owner_email:
        raise ApiError(404, "not_found")
    return user


Owner = Annotated[User, Depends(owner)]


def _list(con: Connection) -> dict[str, Any]:
    return {
        "invites": [asdict(invite) for invite in invites(con)],
        "accounts": account_count(con),
        "max_accounts": MAX_USERS,
    }


def _address(body: Address) -> str:
    email = normalize_email(body.email)
    if email is None:
        raise ApiError(400, "invalid_email")
    return email


@router.get("")
def listed(_: Owner, con: Db) -> dict[str, Any]:
    return _list(con)


@router.post("")
def add(body: Address, _: Owner, ctx: Ctx, con: Db) -> dict[str, Any]:
    added = add_invite(con, _address(body), ctx.now())
    return {**_list(con), "added": added}


@router.delete("")
def remove(body: Address, _: Owner, con: Db) -> dict[str, Any]:
    remove_invite(con, _address(body))
    return _list(con)
