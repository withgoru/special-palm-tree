"""Memos and reminders of links (issue #95)."""

import asyncio
import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from test_feeds_api import World, code_of
from test_items_api import get
from test_saved import KEY, connect_discord, save

from adapters.db import connect, migrate
from adapters.delivery_store import queue_saved
from adapters.reminders import REMINDER_MESSAGES, START_SECONDS, send_reminders
from adapters.services import Reply, ServiceError
from core.delivery import BATCH, MAX_ATTEMPTS, Post, message
from core.fetch import Page
from core.reminder import latest_today, parse_date, parse_time, when
from job import work

SEOUL = "Asia/Seoul"
BERLIN = "Europe/Berlin"
DAY = "2027-03-02"


def at(text: str, zone: str = SEOUL) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(zone)).timestamp())


class Discord:
    def __init__(self) -> None:
        self.bodies: list[str] = []
        self.replies: list[Reply | Exception] = []

    async def send(self, url: str, body: bytes) -> Reply:
        self.bodies.append(json.dumps(json.loads(body), ensure_ascii=False))
        reply = self.replies.pop(0) if self.replies else Reply(204, b"")
        if isinstance(reply, Exception):
            raise reply
        return reply


def run(world: World, discord: Discord, started: int | None = None) -> str:
    return asyncio.run(
        send_reminders(
            world.settings.database_path,
            KEY,
            discord.send,
            lambda: world.time,
            world.time if started is None else started,
        )
    )


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    value = World(tmp_path / "app.db")
    value.settings = replace(value.settings, webhook_key=KEY)
    value.time = at("2027-03-01T12:00")
    yield value


def link(client: TestClient, n: int = 1) -> int:
    return save(client, f"https://example.com/{n}").json()["id"]


def note(
    client: TestClient,
    item_id: int,
    remind_on: str | None = DAY,
    memo: str = "",
    zone: str | None = SEOUL,
):
    return client.patch(
        f"/api/items/{item_id}/note",
        json={"memo": memo, "remind_on": remind_on, "time_zone": zone},
    )


def status(world: World, item_id: int) -> object:
    rows = world.sql("SELECT status FROM reminders WHERE item_id = ?", item_id)
    return rows[0][0] if rows else None


def reminding(world: World, memo: str = "") -> tuple[TestClient, int]:
    """A link with a reminder on DAY, for a user with a webhook."""
    client = world.client()
    connect_discord(world)
    item_id = link(client)
    assert note(client, item_id, memo=memo).status_code == 200
    return client, item_id


@pytest.mark.parametrize(
    ("now", "result"),
    [
        ("2027-03-01T23:59", "wait"),
        ("2027-03-02T08:29", "wait"),
        ("2027-03-02T08:30", "due"),
        ("2027-03-02T23:59", "due"),
        ("2027-03-03T00:00", "due"),
        ("2027-03-03T00:29", "due"),
        ("2027-03-03T00:30", "over"),
    ],
)
def test_the_window_of_a_day(now: str, result: str) -> None:
    assert when(DAY, 510, SEOUL, at(now)) == result


def test_a_skipped_time_is_reached_after_the_gap() -> None:
    # In Berlin the clock jumps from 02:00 to 03:00 on 2027-03-28.
    minute = 2 * 60 + 30
    start = at("2027-03-28T01:00", BERLIN)  # +01:00
    results = [when("2027-03-28", minute, BERLIN, start + m * 60) for m in range(120)]
    assert results.index("due") == 90  # 03:30 summer time


def test_a_repeated_time_is_reached_the_first_time() -> None:
    # 02:30 occurs twice on 2027-10-31; the first is 00:30 UTC.
    first = at("2027-10-31T00:30", "UTC")
    assert when("2027-10-31", 150, BERLIN, first - 60) == "wait"
    assert when("2027-10-31", 150, BERLIN, first) == "due"


def test_parsing() -> None:
    assert parse_time("00:00") == 0
    assert parse_time("23:59") == 1439
    assert parse_time("24:00") is None
    assert parse_time("8:30") is None
    assert parse_date("2027-02-29") is None
    assert parse_date("20270302") is None
    assert latest_today(at("2027-03-01T23:00", "UTC")) == "2027-03-02"


def test_sends_once_at_the_time_with_the_memo(world: World) -> None:
    client, item_id = reminding(world, memo="주말에 보기")
    discord = Discord()
    world.time = at("2027-03-02T08:29")
    assert run(world, discord) == ""

    world.time += 60
    assert run(world, discord) == " reminders=1"
    assert run(world, discord) == ""

    (body,) = discord.bodies
    assert "주말에 보기" in body
    assert "Reminder" in body
    assert status(world, item_id) == "sent"
    (entry,) = get(client, filter="links")["items"]
    assert (entry["remind_on"], entry["remind_status"]) == (DAY, "sent")


def test_the_link_can_be_sent_both_on_saving_and_on_its_date(world: World) -> None:
    _, item_id = reminding(world)
    with closing(connect(world.settings.database_path)) as con:
        queue_saved(con, 1, item_id, world.time)
    world.sql("UPDATE deliveries SET status = 'sent'")
    world.time = at("2027-03-02T09:00")
    assert run(world, Discord()) == " reminders=1"


def test_a_read_link_is_not_sent(world: World) -> None:
    client, item_id = reminding(world)
    client.patch(f"/api/items/{item_id}", json={"read": True})
    world.time = at("2027-03-02T09:00")
    discord = Discord()
    run(world, discord)
    client.patch(f"/api/items/{item_id}", json={"read": False})
    run(world, discord)
    assert discord.bodies == []
    assert status(world, item_id) == "read"


def test_a_new_date_turns_a_read_link_unread_but_a_memo_does_not(world: World) -> None:
    client = world.client()
    item_id = link(client)
    client.patch(f"/api/items/{item_id}", json={"read": True})
    assert note(client, item_id, None, memo="  a\n memo ").json() == {
        "memo": "a memo",
        "remind_on": None,
        "remind_status": None,
        "read": True,
        "remind": {
            "time": "08:30",
            "time_zone": None,
            "connected": False,
            "waiting": False,
        },
    }
    body = note(client, item_id).json()
    assert (body["read"], body["remind_status"]) == (False, "waiting")
    assert body["remind"]["time_zone"] == SEOUL
    assert body["remind"]["waiting"]

    client.patch(f"/api/items/{item_id}", json={"read": True})
    assert note(client, item_id, memo="other").json()["read"] is True


def test_the_date_can_be_cleared(world: World) -> None:
    client, item_id = reminding(world)
    assert note(client, item_id, None).json()["remind_on"] is None
    world.time = at("2027-03-02T09:00")
    discord = Discord()
    run(world, discord)
    assert discord.bodies == []


def test_a_past_date_is_refused_but_a_stored_one_stays(world: World) -> None:
    client = world.client()
    item_id = link(client)
    assert code_of(note(client, item_id, "2027-02-28", memo="x")) == (400, "past_date")
    assert world.sql("SELECT memo FROM items") == [("",)]
    assert note(client, item_id, "2027-03-01").status_code == 200

    world.time = at("2027-03-05T12:00")
    body = note(client, item_id, "2027-03-01", memo="later").json()
    # The job has not run, and the day is over.
    assert (body["memo"], body["remind_status"]) == ("later", "missed")


@pytest.mark.parametrize(
    "body",
    [
        {"memo": "a" * 201, "remind_on": None},
        {"memo": "", "remind_on": "2027-13-01"},
        {"memo": "", "remind_on": "tomorrow"},
        {"memo": ""},
    ],
)
def test_refuses_bad_notes(world: World, body: dict[str, Any]) -> None:
    client = world.client()
    item_id = link(client)
    response = client.patch(f"/api/items/{item_id}/note", json=body)
    assert code_of(response) == (400, "invalid_request")


def test_only_ones_own_links_take_a_note(world: World) -> None:
    item_id = link(world.client())
    other = world.client(2)
    assert code_of(note(other, item_id)) == (404, "not_found")
    ((copy,),) = world.sql(
        "INSERT INTO items (owner_id, dedupe_key, title) VALUES (2, 'c', 't') "
        "RETURNING id"
    )
    assert code_of(note(other, int(str(copy)))) == (404, "not_found")


@pytest.mark.parametrize("state", ["none", "invalid"])
def test_without_a_webhook_it_is_missed_and_never_sent(
    world: World, state: str
) -> None:
    client, item_id = reminding(world)
    world.sql("UPDATE users SET webhook_status = ?", state)
    assert get(client, filter="links")["remind"]["connected"] is False
    world.time = at("2027-03-02T08:30")
    discord = Discord()
    run(world, discord)
    connect_discord(world)
    run(world, discord)
    assert discord.bodies == []
    assert status(world, item_id) == "missed"


def test_a_day_that_passed_without_a_run_is_missed(world: World) -> None:
    _, item_id = reminding(world)
    world.time = at("2027-03-03T00:30")
    discord = Discord()
    run(world, discord)
    assert (discord.bodies, status(world, item_id)) == ([], "missed")


def test_a_late_run_on_the_day_still_sends(world: World) -> None:
    reminding(world)
    world.time = at("2027-03-02T22:00")
    assert run(world, Discord()) == " reminders=1"


def test_a_changed_time_of_day_is_followed(world: World) -> None:
    client, _ = reminding(world)
    response = client.put(
        "/api/me/reminder", json={"time": "21:05", "time_zone": BERLIN}
    )
    assert response.json() == {"remind_time": "21:05", "time_zone": BERLIN}
    assert client.get("/api/me").json()["remind_time"] == "21:05"
    world.time = at("2027-03-02T21:04", BERLIN)
    assert run(world, Discord()) == ""
    world.time += 60
    assert run(world, Discord()) == " reminders=1"


def at_the_end_of_the_day(world: World, links: int = 1) -> TestClient:
    """Reminders on DAY at 23:59, with a webhook."""
    client = world.client()
    connect_discord(world)
    for n in range(links):
        note(client, link(client, n))
    client.put("/api/me/reminder", json={"time": "23:59", "time_zone": SEOUL})
    world.time = at("2027-03-02T23:59")
    return client


def statuses(world: World) -> list[object]:
    return [row[0] for row in world.sql("SELECT status FROM reminders")]


def test_what_one_run_cannot_send_goes_after_midnight(world: World) -> None:
    client = at_the_end_of_the_day(world, REMINDER_MESSAGES * BATCH + 1)
    discord = Discord()
    assert run(world, discord) == f" reminders={1}"
    world.time += 60
    # Still shown as waiting, not as missed.
    shown = get(client, filter="links")["items"]
    assert "waiting" in {entry["remind_status"] for entry in shown}
    while run(world, discord):
        pass
    assert set(statuses(world)) == {"sent"}


@pytest.mark.parametrize("failed", [False, True])
def test_a_late_reminder_survives_midnight(world: World, failed: bool) -> None:
    """A run that was skipped, or a try that failed, at 23:59."""
    at_the_end_of_the_day(world)
    discord = Discord()
    if failed:
        discord.replies = [ServiceError("timeout")]
        run(world, discord)
    world.time += 120
    assert run(world, discord) == " reminders=1"
    assert statuses(world) == ["sent"]


def test_no_grace_for_a_disconnected_webhook(world: World) -> None:
    at_the_end_of_the_day(world)
    world.sql("UPDATE users SET webhook_status = 'invalid'")
    discord = Discord()
    run(world, discord)
    connect_discord(world)
    world.time += 120
    run(world, discord)
    assert (discord.bodies, statuses(world)) == ([], ["missed"])


@pytest.mark.parametrize(
    "body",
    [
        {"time": "08:30", "time_zone": "localtime"},
        {"time": "08:30", "time_zone": "Factory"},
        {"time": "25:00", "time_zone": SEOUL},
        {"time": "08:30", "time_zone": "Mars/Base"},
        {"time": "08:30", "time_zone": "../etc"},
    ],
)
def test_refuses_bad_preferences(world: World, body: dict[str, str]) -> None:
    response = world.client().put("/api/me/reminder", json=body)
    assert code_of(response) == (400, "invalid_request")


def test_a_legacy_zone_name_of_a_browser_is_taken(world: World) -> None:
    client = world.client()
    body = note(client, link(client), zone="Asia/Calcutta").json()
    assert body["remind"]["time_zone"] == "Asia/Calcutta"


def test_a_failure_is_retried_on_the_day_and_then_given_up(world: World) -> None:
    _, item_id = reminding(world)
    discord = Discord()
    discord.replies = [ServiceError("timeout")] * MAX_ATTEMPTS
    world.time = at("2027-03-02T09:00")
    assert run(world, discord) == " reminder_error=timeout"
    assert run(world, discord) == ""
    for _ in range(MAX_ATTEMPTS - 1):
        world.time += 3600
        run(world, discord)
    assert len(discord.bodies) == MAX_ATTEMPTS
    assert status(world, item_id) == "missed"


def test_a_rate_limit_waits_but_not_past_the_day(world: World) -> None:
    _, item_id = reminding(world)
    discord = Discord()
    discord.replies = [Reply(429, b"", "86400")]
    world.time = at("2027-03-02T09:00")
    assert run(world, discord) == " reminder_error=http_429"
    assert world.sql("SELECT attempts FROM reminders") == [(0,)]
    world.time = at("2027-03-03T00:30")
    run(world, discord)
    assert (len(discord.bodies), status(world, item_id)) == (1, "missed")


def test_a_refused_webhook_ends_it(world: World) -> None:
    _, item_id = reminding(world)
    discord = Discord()
    discord.replies = [Reply(404, b"")]
    world.time = at("2027-03-02T09:00")
    run(world, discord)
    assert world.sql("SELECT webhook_status FROM users") == [("invalid",)]
    assert status(world, item_id) == "missed"


def test_one_message_per_user_and_a_bounded_number_per_run(world: World) -> None:
    for user in range(1, REMINDER_MESSAGES + 2):
        client = world.client(user)
        connect_discord(world, user)
        for n in range(BATCH + 1):
            note(client, link(client, n))
    discord = Discord()
    world.time = at("2027-03-02T09:00")
    assert run(world, discord) == f" reminders={REMINDER_MESSAGES}"
    assert world.sql("SELECT count(*) FROM reminders WHERE status = 'sent'") == [
        (REMINDER_MESSAGES * BATCH,)
    ]


def test_no_send_starts_late_in_a_run(world: World) -> None:
    reminding(world)
    world.time = at("2027-03-02T09:00")
    assert run(world, Discord(), started=world.time - START_SECONDS) == ""


def test_deleting_a_link_or_the_account_drops_the_reminder(world: World) -> None:
    client, item_id = reminding(world)
    client.delete(f"/api/items/{item_id}")
    assert world.sql("SELECT * FROM reminders") == []
    note(client, link(client, 2))
    world.sql("DELETE FROM users")
    assert world.sql("SELECT * FROM reminders") == []


def test_mentions_and_markdown_of_a_memo_are_inert() -> None:
    post = Post(
        "https://example.com/",
        "t",
        "s",
        "",
        True,
        True,
        "@everyone <@123> [x](https://evil.example)",
    )
    body = json.dumps(json.loads(message([post], "ko")), ensure_ascii=False)
    assert '"allowed_mentions": {"parse": []}' in body
    assert r"\\<@123\\>" in body
    assert r"\\[x\\]\\(" in body
    assert "알림" in body


def test_the_largest_reminders_fit_a_message() -> None:
    post = Post(
        "https://example.com/", "*" * 500, "*" * 1000, "", True, True, "*" * 200
    )
    embeds = json.loads(message([post] * BATCH, "en"))["embeds"]
    total = sum(
        len(e["title"]) + len(e["description"]) + len(e["footer"]["text"])
        for e in embeds
    )
    assert total <= 6000


def test_the_earlier_code_still_queues_after_the_migration(tmp_path: Path) -> None:
    """The statements of the previous release that the new columns could break."""
    with closing(connect(tmp_path / "app.db")) as con:
        migrate(con)
        con.execute("INSERT INTO users (id, email) VALUES (1, 'a@example.com')")
        con.execute("INSERT INTO items (id, owner_id, dedupe_key) VALUES (1, 1, 'k')")
        con.execute(
            "INSERT INTO deliveries (user_id, item_id) VALUES (1, 1) "
            "ON CONFLICT (user_id, item_id) DO NOTHING"
        )


def test_the_job_sends_what_is_due(world: World) -> None:
    reminding(world)
    world.time = at("2027-03-02T09:00")
    discord = Discord()

    async def nothing(url: str, **_: object) -> Page:
        raise AssertionError(url)

    # The link itself was read by an earlier run.
    world.sql("UPDATE items SET pending_notify = NULL")
    fields = asyncio.run(
        work(world.settings, nothing, discord.send, nothing, lambda: world.time)
    )

    assert " reminders=1" in fields


def test_a_link_saved_by_the_shortcut_takes_a_reminder(world: World) -> None:
    client = world.client()
    connect_discord(world)
    key = client.post("/api/me/save-key").json()["secret"]
    response = client.post(
        "/api/shortcut",
        json={"url": "https://example.com/shared"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 200
    (entry,) = get(client, filter="links")["items"]
    assert note(client, entry["id"]).status_code == 200
    world.time = at("2027-03-02T09:00")
    assert run(world, Discord()) == " reminders=1"
