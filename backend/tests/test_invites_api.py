from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_account_api import signed_in
from test_auth_api import World, ask, check

from adapters.config import load_settings
from api.app import create_app

OWNER = "owner@example.com"
OTHER = "other@example.com"
PATH = "/api/invites"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    yield World(tmp_path / "app.db")


def owned(world: World) -> None:
    world.settings = replace(world.settings, owner_email=OWNER)


def call(client: TestClient, method: str, email: str):
    return client.request(method, PATH, json={"email": email})


def test_owner_invites_and_takes_back(world: World) -> None:
    owned(world)
    owner = signed_in(world, OWNER, "203.0.113.1")

    added = call(owner, "POST", "  New@Example.com ")

    assert added.status_code == 200
    body = added.json()
    assert body["added"] is True
    assert (body["accounts"], body["max_accounts"]) == (1, 10)
    assert {"email": "new@example.com", "joined": False} in body["invites"]
    assert {"email": OWNER, "joined": True} in body["invites"]
    assert call(owner, "POST", "new@example.com").json()["added"] is False

    removed = call(owner, "DELETE", "NEW@example.com")

    assert [i["email"] for i in removed.json()["invites"]] == [OWNER]
    assert owner.get(PATH).json() == removed.json()


def test_rejects_what_is_not_an_address(world: World) -> None:
    owned(world)
    owner = signed_in(world, OWNER, "203.0.113.1")

    for method in ("POST", "DELETE"):
        response = call(owner, method, "not an address")
        assert (response.status_code, response.json()) == (
            400,
            {"error": "invalid_email"},
        )


@pytest.mark.parametrize("setting", [OWNER, ""])
def test_nobody_else_sees_or_changes_it(world: World, setting: str) -> None:
    world.settings = replace(world.settings, owner_email=setting)
    # Without the setting, not even the would-be Owner.
    other = signed_in(world, OTHER if setting else OWNER, "203.0.113.2")
    world.invite("waiting@example.com")
    before = world.sql("SELECT email FROM invites ORDER BY email")

    answers = [
        other.get(PATH),
        call(other, "POST", "friend@example.com"),
        call(other, "DELETE", "waiting@example.com"),
    ]

    assert [(a.status_code, a.json()) for a in answers] == [
        (404, {"error": "not_found"})
    ] * 3
    assert world.sql("SELECT email FROM invites ORDER BY email") == before


def test_needs_a_session_and_our_origin(world: World) -> None:
    owned(world)
    owner = signed_in(world, OWNER, "203.0.113.1")
    stranger = TestClient(create_app(world.settings), base_url="https://testserver")

    assert stranger.get(PATH).status_code == 401
    forged = owner.post(
        PATH, json={"email": OTHER}, headers={"Origin": "https://evil.example"}
    )
    assert forged.status_code == 403


def test_the_setting_is_normalized() -> None:
    assert load_settings({"OWNER_EMAIL": " Owner@Example.com "}).owner_email == OWNER
    assert load_settings({"OWNER_EMAIL": "nonsense"}).owner_email == ""
    assert OWNER not in repr(load_settings({"OWNER_EMAIL": OWNER}))


def test_an_invite_that_was_used_stays(world: World) -> None:
    owned(world)
    owner = signed_in(world, OWNER, "203.0.113.1")
    call(owner, "POST", OTHER)
    # Signs up after the Owner's list was read.
    signed_in(world, OTHER, "203.0.113.2")

    body = call(owner, "DELETE", OTHER).json()

    assert {"email": OTHER, "joined": True} in body["invites"]
    assert world.sql("SELECT 1 FROM invites WHERE email = ?", OTHER)


def test_a_removed_invite_refuses_the_code_already_sent(world: World) -> None:
    owned(world)
    owner = signed_in(world, OWNER, "203.0.113.1")
    call(owner, "POST", OTHER)
    client = world.client("203.0.113.2")
    ask(client, OTHER)
    code = world.mails[-1]["code"]

    call(owner, "DELETE", OTHER)

    assert check(client, code, OTHER).status_code == 400
    assert world.sql("SELECT 1 FROM users WHERE email = ?", OTHER) == []
