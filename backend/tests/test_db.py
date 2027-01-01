import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from adapters.db import MigrationError, connect, migrate


@pytest.fixture
def con(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(tmp_path / "data" / "app.db")) as connection:
        yield connection


def write(directory: Path, name: str, sql: str) -> None:
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(sql, encoding="utf-8")


def tables(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    return {name for (name,) in rows}


def pragma(con: sqlite3.Connection, name: str) -> object:
    return con.execute(f"PRAGMA {name}").fetchone()[0]


def test_every_connection_has_the_pragmas(tmp_path: Path) -> None:
    for _ in range(2):
        with closing(connect(tmp_path / "app.db")) as con:
            assert pragma(con, "foreign_keys") == 1
            assert pragma(con, "busy_timeout") == 5000
            assert pragma(con, "journal_mode") == "wal"


def test_real_migrations_apply_once(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    with closing(connect(path)) as con:
        assert migrate(con) == [
            "0001_init.sql",
            "0002_schema.sql",
            "0003_item_list.sql",
            "0004_saved_list.sql",
            "0005_links.sql",
            "0006_pending_links.sql",
            "0007_save_keys.sql",
            "0008_link_reminders.sql",
        ]
    with closing(connect(path)) as con:
        assert migrate(con) == []
        assert "users" in tables(con)
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            con.execute("INSERT INTO rate_events (user_id, kind) VALUES (9, 'x')")


def test_applies_in_order_and_only_new_files(
    con: sqlite3.Connection, tmp_path: Path
) -> None:
    files = tmp_path / "m"
    write(files, "0002_b.sql", "INSERT INTO t VALUES ('b;') -- no semicolon")
    write(files, "0001_a.sql", "CREATE TABLE t (x); -- trailing comment")

    assert migrate(con, files) == ["0001_a.sql", "0002_b.sql"]
    write(files, "0003_c.sql", "INSERT INTO t VALUES ('c');")
    assert migrate(con, files) == ["0003_c.sql"]
    assert con.execute("SELECT x FROM t").fetchall() == [("b;",), ("c",)]


@pytest.mark.parametrize(
    "bad",
    [
        "INSERT INTO missing VALUES (1);",
        "not sql",
        "COMMIT;",
        "SAVEPOINT s;",
        "SELECT 'unterminated",
    ],
)
def test_failed_migration_leaves_nothing(
    con: sqlite3.Connection, tmp_path: Path, bad: str
) -> None:
    files = tmp_path / "m"
    write(files, "0001_a.sql", "CREATE TABLE a (x);")
    partial = "CREATE TABLE b (x); INSERT INTO a VALUES (1); "
    write(files, "0002_b.sql", partial + bad)

    with pytest.raises((sqlite3.DatabaseError, MigrationError)):
        migrate(con, files)

    assert tables(con) == {"a", "schema_migrations"}
    assert con.execute("SELECT count(*) FROM a").fetchone() == (0,)
    assert not con.in_transaction
    write(files, "0002_b.sql", "CREATE TABLE b (x);")
    assert migrate(con, files) == ["0002_b.sql"]
