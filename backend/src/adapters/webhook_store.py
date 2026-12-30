"""A user's webhook and test sends in SQLite. Callers pass the time."""

import sqlite3

from adapters.db import write
from core.webhook import TEST_WINDOW, TESTS_PER_HOUR

RATE_KIND = "webhook_test"


def stored_webhook(con: sqlite3.Connection, user_id: int) -> str | None:
    """The encrypted address."""
    row = con.execute(
        "SELECT webhook_enc FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return None if row is None else row[0]


def reserve_test(con: sqlite3.Connection, user_id: int, now: int) -> bool:
    """Count one test send before it is made. False at the limit."""
    with write(con):
        (recent,) = con.execute(
            "SELECT count(*) FROM rate_events "
            "WHERE user_id = ? AND kind = ? AND created_at > ?",
            (user_id, RATE_KIND, now - TEST_WINDOW),
        ).fetchone()
        if recent >= TESTS_PER_HOUR:
            return False
        con.execute(
            "INSERT INTO rate_events (user_id, kind, created_at) VALUES (?, ?, ?)",
            (user_id, RATE_KIND, now),
        )
    return True


def save_webhook(
    con: sqlite3.Connection, user_id: int, value: str, previous: str | None
) -> bool:
    """False if the webhook is no longer the one seen before the test send."""
    changed = con.execute(
        "UPDATE users SET webhook_enc = ?, webhook_status = 'ok', "
        "webhook_blocked_until = NULL WHERE id = ? AND webhook_enc IS ?",
        (value, user_id, previous),
    )
    return changed.rowcount == 1


def remove_webhook(con: sqlite3.Connection, user_id: int) -> None:
    """Also drop what was still waiting to be sent to it."""
    with write(con):
        con.execute(
            "UPDATE users SET webhook_enc = NULL, webhook_status = 'none', "
            "webhook_blocked_until = NULL WHERE id = ?",
            (user_id,),
        )
        con.execute(
            "DELETE FROM deliveries WHERE user_id = ? AND status = 'pending'",
            (user_id,),
        )


def set_locale(con: sqlite3.Connection, user_id: int, locale: str) -> None:
    con.execute("UPDATE users SET locale = ? WHERE id = ?", (locale, user_id))
