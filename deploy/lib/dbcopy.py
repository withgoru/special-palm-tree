"""Consistent copy of the live database (SQLite online backup): dbcopy.py SRC DST"""

import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


def copy_database(source: Path, target: Path) -> None:
    # Creating the file first keeps it private; connect() would use the umask.
    os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        # mode=rw: fail instead of creating an empty source.
        with closing(sqlite3.connect(f"{source.as_uri()}?mode=rw", uri=True)) as src:
            with closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
    except BaseException:
        target.unlink()
        raise


if __name__ == "__main__":
    copy_database(Path(sys.argv[1]).absolute(), Path(sys.argv[2]).absolute())
