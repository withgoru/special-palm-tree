"""SQLite connections and the migration runner."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

BUSY_TIMEOUT_MS = 5000
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


class MigrationError(Exception):
    pass


def connect(path: Path, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """The only way to open the database: foreign keys are off by default.

    The connection is in autocommit mode, so transactions are explicit.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(
        path, isolation_level=None, check_same_thread=check_same_thread
    )
    try:
        con.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
    except BaseException:
        con.close()
        raise
    return con


@contextmanager
def write(con: sqlite3.Connection) -> Generator[None]:
    """A write transaction. Never hold one across a network call."""
    # IMMEDIATE: a check and the write that depends on it cannot be interleaved.
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
        con.execute("COMMIT")
    finally:
        if con.in_transaction:
            con.execute("ROLLBACK")


def _statements(sql: str) -> list[str]:
    # executescript() would commit on its own, so split and run one at a time.
    statements: list[str] = []
    pending = ""
    # The extra ";" ends a last statement that has none, even after a comment.
    for part in f"{sql}\n;".split(";"):
        pending += f"{part};"
        if sqlite3.complete_statement(pending):
            statements.append(pending)
            pending = ""
    if pending:
        raise MigrationError("unterminated statement")
    return statements


def _deny_transactions(action: int, *_: object) -> int:
    # A COMMIT or ROLLBACK inside a file would break atomicity.
    if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _apply(con: sqlite3.Connection, path: Path) -> bool:
    statements = _statements(path.read_text(encoding="utf-8"))
    # Lock first, then check, so two runners cannot both apply a file.
    con.execute("BEGIN IMMEDIATE")
    try:
        row = con.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", (path.name,)
        ).fetchone()
        if row is None:
            con.set_authorizer(_deny_transactions)
            try:
                for statement in statements:
                    con.execute(statement)
            finally:
                con.set_authorizer(None)
            con.execute("INSERT INTO schema_migrations (name) VALUES (?)", (path.name,))
        con.execute("COMMIT")
    except BaseException:
        # Some errors have already rolled the transaction back.
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    return row is None


def migrate(con: sqlite3.Connection, directory: Path = MIGRATIONS) -> list[str]:
    """Apply new files in name order, each atomically. Return the names applied."""
    con.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "name TEXT NOT NULL PRIMARY KEY, "
        "applied_at INTEGER NOT NULL DEFAULT (unixepoch()))"
    )
    return [path.name for path in sorted(directory.glob("*.sql")) if _apply(con, path)]
