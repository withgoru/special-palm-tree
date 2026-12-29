"""Apply pending migrations: python src/migrate.py"""

from contextlib import closing

from adapters.config import load_settings
from adapters.db import connect, migrate

if __name__ == "__main__":
    with closing(connect(load_settings().database_path)) as con:
        applied = migrate(con)
    print(f"migrate status=ok applied={len(applied)}")
