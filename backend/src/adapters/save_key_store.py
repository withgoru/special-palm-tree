"""The save-only keys in SQLite. Only hashes are stored. Callers pass the time."""

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class KeyInfo:
    created_at: int
    last_used_at: int | None


@dataclass(frozen=True)
class KeyOwner:
    user_id: int
    locale: str


def put_key(con: sqlite3.Connection, user_id: int, key_hash: str, now: int) -> None:
    """Replaces the previous key, which stops working."""
    con.execute(
        "INSERT INTO save_keys (user_id, key_hash, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT (user_id) DO UPDATE SET key_hash = excluded.key_hash, "
        "created_at = excluded.created_at, last_used_at = NULL",
        (user_id, key_hash, now),
    )


def key_info(con: sqlite3.Connection, user_id: int) -> KeyInfo | None:
    row = con.execute(
        "SELECT created_at, last_used_at FROM save_keys WHERE user_id = ?", (user_id,)
    ).fetchone()
    return None if row is None else KeyInfo(*row)


def delete_key(con: sqlite3.Connection, user_id: int) -> None:
    con.execute("DELETE FROM save_keys WHERE user_id = ?", (user_id,))


def use_key(con: sqlite3.Connection, key_hash: str, now: int) -> KeyOwner | None:
    """Whose key this is, noting the use. None for an unknown or revoked one."""
    # Read first: a wrong key must not take the write lock.
    row = con.execute(
        "SELECT users.id, users.locale FROM save_keys "
        "JOIN users ON users.id = save_keys.user_id WHERE save_keys.key_hash = ?",
        (key_hash,),
    ).fetchone()
    if row is None:
        return None
    used = con.execute(
        "UPDATE save_keys SET last_used_at = ? WHERE key_hash = ?", (now, key_hash)
    )
    # Revoked in between.
    return KeyOwner(*row) if used.rowcount == 1 else None
