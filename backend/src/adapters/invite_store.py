"""Who may sign up (design.md 4). Only the Owner reads or changes this list."""

import sqlite3
from dataclasses import dataclass

from adapters.db import write


@dataclass(frozen=True)
class Invite:
    email: str
    # An account with this address exists. Removing its invite would not stop it.
    joined: bool


def invites(con: sqlite3.Connection) -> list[Invite]:
    rows = con.execute(
        "SELECT invites.email, users.id IS NOT NULL FROM invites "
        "LEFT JOIN users ON users.email = invites.email "
        "ORDER BY invites.created_at DESC, invites.email"
    ).fetchall()
    return [Invite(email, bool(joined)) for email, joined in rows]


def account_count(con: sqlite3.Connection) -> int:
    (count,) = con.execute("SELECT count(*) FROM users").fetchone()
    return count


def add_invite(con: sqlite3.Connection, email: str, now: int) -> bool:
    """False if the address was invited already. email is normalized."""
    added = con.execute(
        "INSERT INTO invites (email, created_at) VALUES (?, ?) "
        "ON CONFLICT (email) DO NOTHING",
        (email, now),
    )
    return added.rowcount == 1


def remove_invite(con: sqlite3.Connection, email: str) -> None:
    """Take back an invite that has not been used.

    One with an account stays: removing it would not stop the account, and the list
    that comes back shows that it signed up.
    """
    # Someone else's address: it does not linger in free pages and later backups.
    con.execute("PRAGMA secure_delete = ON")
    with write(con):
        con.execute(
            "DELETE FROM invites WHERE email = ? "
            "AND NOT EXISTS (SELECT 1 FROM users WHERE users.email = invites.email)",
            (email,),
        )
