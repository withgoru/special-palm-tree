"""Login codes, accounts and sessions in SQLite. Callers pass the time."""

import hmac
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from core.auth import (
    CODE_TTL,
    DAY,
    HOUR,
    IP_PER_HOUR,
    MAX_ATTEMPTS,
    MAX_USERS,
    MINUTE,
    SESSION_TTL,
    Locale,
    SendCounts,
    may_send,
)


@dataclass(frozen=True)
class User:
    id: int
    email: str
    locale: str
    webhook_status: str


class InvalidCode(Exception):
    pass


class SignupClosed(Exception):
    pass


@contextmanager
def _write(con: sqlite3.Connection) -> Generator[None]:
    # IMMEDIATE: a check and the write that depends on it cannot be interleaved.
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
        con.execute("COMMIT")
    finally:
        if con.in_transaction:
            con.execute("ROLLBACK")


def _count(con: sqlite3.Connection, sql: str, *values: object) -> int:
    return con.execute(sql, values).fetchone()[0]


def _exists(con: sqlite3.Connection, sql: str, *values: object) -> bool:
    return con.execute(sql, values).fetchone() is not None


def record_request(
    con: sqlite3.Connection,
    *,
    now: int,
    email: str,
    email_hash: str,
    ip_hash: str,
    challenge_hash: str,
    code_hash: str,
    signup_open: bool,
) -> bool:
    """Apply the limits and store the request. True if the code must be mailed."""
    with _write(con):
        from_ip = _count(
            con,
            "SELECT count(*) FROM login_codes WHERE ip_hash = ? AND created_at > ?",
            ip_hash,
            now - HOUR,
        )
        # Not stored: otherwise repeating would keep the address blocked forever.
        if from_ip >= IP_PER_HOUR:
            return False
        has_account = _exists(con, "SELECT 1 FROM users WHERE email = ?", email)
        allowed = (
            signup_open
            or has_account
            or _exists(con, "SELECT 1 FROM invites WHERE email = ?", email)
        )
        sent = (
            "SELECT count(*) FROM login_codes "
            "WHERE code_hash IS NOT NULL AND created_at > ?"
        )
        by_email = f"{sent} AND email_hash = ?"
        counts = SendCounts(
            email_last_minute=_count(con, by_email, now - MINUTE, email_hash),
            email_last_day=_count(con, by_email, now - DAY, email_hash),
            total_last_day=_count(con, sent, now - DAY),
        )
        send = allowed and may_send(counts, has_account=has_account)
        # A code for another address is discarded even if nothing is mailed, so
        # that whether it still works says nothing about this address.
        con.execute(
            "UPDATE login_codes SET used_at = ? "
            "WHERE challenge_hash = ? AND used_at IS NULL AND (? OR email_hash != ?)",
            (now, challenge_hash, send, email_hash),
        )
        con.execute(
            "INSERT INTO login_codes (email_hash, challenge_hash, code_hash, "
            "expires_at, created_at, ip_hash) VALUES (?, ?, ?, ?, ?, ?)",
            (
                email_hash,
                challenge_hash,
                code_hash if send else None,
                now + CODE_TTL,
                now,
                ip_hash,
            ),
        )
    return send


def _use_code(
    con: sqlite3.Connection,
    now: int,
    email_hash: str,
    challenge_hash: str,
    code_hash: str,
) -> None:
    # The attempt is counted and committed before anything is compared. Rows that
    # were never mailed are written too: both cases must take the same time.
    rows = con.execute(
        "UPDATE login_codes SET attempts = attempts + 1 "
        "WHERE challenge_hash = ? AND used_at IS NULL "
        "AND expires_at > ? AND attempts < ? "
        "RETURNING id, email_hash, code_hash",
        (challenge_hash, now, MAX_ATTEMPTS),
    ).fetchall()
    for row_id, row_email_hash, row_code_hash in rows:
        if (
            row_code_hash is not None
            and hmac.compare_digest(row_email_hash, email_hash)
            and hmac.compare_digest(row_code_hash, code_hash)
        ):
            used = con.execute(
                "UPDATE login_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (now, row_id),
            )
            if used.rowcount == 1:
                return
    raise InvalidCode


def log_in(
    con: sqlite3.Connection,
    *,
    now: int,
    email: str,
    email_hash: str,
    challenge_hash: str,
    code_hash: str,
    session_hash: str,
    locale: Locale | None,
    shown_locale: Locale,
    signup_open: bool,
) -> None:
    """Use the code, create the account if needed, and start a session."""
    _use_code(con, now, email_hash, challenge_hash, code_hash)
    with _write(con):
        row = con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row is not None:
            user_id: int = row[0]
            if locale:
                con.execute(
                    "UPDATE users SET locale = ? WHERE id = ?", (locale, user_id)
                )
        else:
            created = con.execute(
                "INSERT INTO users (email, locale, created_at) SELECT ?, ?, ? "
                "WHERE (SELECT count(*) FROM users) < ? "
                "AND (? OR EXISTS (SELECT 1 FROM invites WHERE email = ?))",
                (email, locale or shown_locale, now, MAX_USERS, signup_open, email),
            )
            if created.rowcount != 1 or created.lastrowid is None:
                if signup_open or _exists(
                    con, "SELECT 1 FROM invites WHERE email = ?", email
                ):
                    raise SignupClosed
                raise InvalidCode
            user_id = created.lastrowid
        con.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) "
            "VALUES (?, ?, ?, ?)",
            (session_hash, user_id, now + SESSION_TTL, now),
        )


def session_user(con: sqlite3.Connection, session_hash: str, now: int) -> User | None:
    row = con.execute(
        "SELECT users.id, users.email, users.locale, users.webhook_status "
        "FROM sessions JOIN users ON users.id = sessions.user_id "
        "WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
        (session_hash, now),
    ).fetchone()
    return None if row is None else User(*row)


def delete_session(con: sqlite3.Connection, session_hash: str) -> None:
    con.execute("DELETE FROM sessions WHERE token_hash = ?", (session_hash,))


def delete_user_sessions(con: sqlite3.Connection, user_id: int) -> None:
    con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
