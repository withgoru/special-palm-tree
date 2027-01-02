"""The daily cleanup of what is no longer kept (design.md 6). Callers pass the time.

What it removes is gone for good. Each run does at most BATCH rows of each kind, each
kind in its own short write transaction, and the day counts as done only once nothing
is left, so that a backlog is spread over the runs of the job.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from adapters.db import connect, write
from core.auth import DAY

BATCH = 500
# A post's content, by the time since it was stored.
KEEP_READ = 90 * DAY  # if every subscriber has read it
KEEP_ANY = 180 * DAY
# Login codes and rate counters. The longest limit looks back this far.
KEEP_COUNTED = DAY
# Deletion records must outlive every copy that could bring the account back: a backup
# is gone after 30 days at most (docs/operations.md). Twice that, for a late removal.
KEEP_DELETED = 60 * DAY
# app_state: when a cleanup last left nothing to do (unix seconds).
CLEANED_AT = "cleaned_at"

# Only posts: a saved item has no feed_id. Takes the two cutoffs.
# A feed without subscribers does not count as read by all of them.
_IS_OLD = (
    "feed_id IN (SELECT id FROM feeds) "
    "AND (url <> '' OR title <> '' OR summary <> '') "
    "AND created_at <= ? AND (created_at <= ? OR ("
    "EXISTS (SELECT 1 FROM subscriptions WHERE subscriptions.feed_id = items.feed_id) "
    "AND NOT EXISTS (SELECT 1 FROM subscriptions "
    "WHERE subscriptions.feed_id = items.feed_id AND NOT EXISTS ("
    "SELECT 1 FROM item_states WHERE item_states.user_id = subscriptions.user_id "
    "AND item_states.item_id = items.id AND item_states.read_at IS NOT NULL))))"
)
# The search can read every post. It runs outside a transaction, where it blocks no
# writer, so _BLANK asks again.
_FIND = f"SELECT id FROM items WHERE {_IS_OLD} LIMIT ?"  # noqa: S608
_BLANK = (
    f"UPDATE items SET url = '', title = '', summary = '' WHERE id = ? AND {_IS_OLD}"  # noqa: S608
)

# Each takes its cutoff and the batch size.
_PURGES = (
    "DELETE FROM sessions WHERE rowid IN "
    "(SELECT rowid FROM sessions WHERE expires_at <= ? LIMIT ?)",
    "DELETE FROM login_codes WHERE id IN "
    "(SELECT id FROM login_codes WHERE created_at <= ? LIMIT ?)",
    "DELETE FROM rate_events WHERE rowid IN "
    "(SELECT rowid FROM rate_events WHERE created_at <= ? LIMIT ?)",
    "DELETE FROM deleted_accounts WHERE user_id IN "
    "(SELECT user_id FROM deleted_accounts WHERE deleted_at <= ? LIMIT ?)",
)


def _old_posts(con: sqlite3.Connection, now: int) -> list[int]:
    rows = con.execute(_FIND, (now - KEEP_READ, now - KEEP_ANY, BATCH))
    return [row[0] for row in rows.fetchall()]


def _blank(con: sqlite3.Connection, ids: list[int], now: int) -> int:
    """Empty old posts. The row and its dedupe_key stay, so it is never new again."""
    cutoffs = (now - KEEP_READ, now - KEEP_ANY)
    with write(con):
        blanked = [
            (id_,) for id_ in ids if con.execute(_BLANK, (id_, *cutoffs)).rowcount
        ]
        # There is nothing left to send. What was sent or failed stays on record.
        con.executemany(
            "DELETE FROM deliveries WHERE item_id = ? AND status = 'pending'", blanked
        )
    return len(blanked)


def _is_due(con: sqlite3.Connection, now: int) -> bool:
    row = con.execute(
        "SELECT value FROM app_state WHERE key = ?", (CLEANED_AT,)
    ).fetchone()
    return row is None or now - int(row[0]) >= DAY


def clean_up(database_path: Path, now: Callable[[], int]) -> str:
    """One bounded step of the day's cleanup, if it is not done. Return log fields."""
    with closing(connect(database_path)) as con:
        time = now()
        if not _is_due(con, time):
            return ""
        found = _old_posts(con, time)
        blanked = _blank(con, found, time) if found else 0
        purged: list[int] = []
        cutoffs = (time, time - KEEP_COUNTED, time - KEEP_COUNTED, time - KEEP_DELETED)
        for statement, cutoff in zip(_PURGES, cutoffs, strict=True):
            # One statement, so it is its own transaction.
            purged.append(con.execute(statement, (cutoff, BATCH)).rowcount)
        # A full batch of candidates may have more behind it, blanked or not.
        if max(len(found), *purged) < BATCH:
            con.execute(
                "INSERT INTO app_state (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (CLEANED_AT, str(time)),
            )
    fields = f" blanked={blanked}" if blanked else ""
    return fields + (f" purged={sum(purged)}" if any(purged) else "")
