"""Daily backup, run as spt-backup: copy the database and upload it to a private bucket.

The token is the VM service account's, from the metadata server. The account only
needs permission to create objects; the bucket's lifecycle rule deletes old ones.
After an upload the time goes into app_state, which GET /api/health/backup reads.
"""

import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

from dbcopy import copy_database

_METADATA = "http://169.254.169.254/computeMetadata/v1/instance/service-accounts"
TOKEN_URL = f"{_METADATA}/default/token"
UPLOAD_URL = "https://storage.googleapis.com/upload/storage/v1/b/{bucket}/o?{query}"
BUCKET_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]")


def record(database: Path, now: float) -> None:
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as con:
        with con:
            con.execute(
                "INSERT INTO app_state (key, value) VALUES ('last_backup_at', ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (str(int(now)),),
            )


def backup(
    database: Path,
    work: Path,
    bucket: str,
    opener: urllib.request.OpenerDirector,
    now: float,
) -> str:
    if not BUCKET_PATTERN.fullmatch(bucket):
        raise ValueError("BACKUP_BUCKET is not set or not a bucket name")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
    name = f"app-{stamp}.db.gz"
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        copy = Path(temporary) / "app.db"
        copy_database(database, copy)
        packed = Path(temporary) / name
        with copy.open("rb") as source, gzip.open(packed, "wb") as target:
            shutil.copyfileobj(source, target)
        token_request = urllib.request.Request(  # noqa: S310
            TOKEN_URL, headers={"Metadata-Flavor": "Google"}
        )
        with opener.open(token_request, timeout=10) as response:
            token = json.load(response)["access_token"]
        # ifGenerationMatch=0: only create, never overwrite.
        query = urllib.parse.urlencode(
            {"uploadType": "media", "name": name, "ifGenerationMatch": "0"}
        )
        with packed.open("rb") as body:
            upload = urllib.request.Request(  # noqa: S310
                UPLOAD_URL.format(bucket=bucket, query=query),
                data=body,
                method="POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/gzip",
                    "Content-Length": str(packed.stat().st_size),
                },
            )
            with opener.open(upload, timeout=600) as response:
                response.read()
    record(database, now)
    return name


def main() -> int:
    try:
        name = backup(
            Path(os.environ.get("DATABASE_PATH", "/var/lib/spt/app.db")),
            Path(os.environ.get("STATE_DIRECTORY", "/var/lib/spt-backup")),
            os.environ.get("BACKUP_BUCKET", ""),
            urllib.request.build_opener(urllib.request.ProxyHandler({})),
            time.time(),
        )
    except Exception as error:
        # The class and HTTP status only: messages may carry URLs.
        status = getattr(error, "code", "")
        print(f"backup status=error reason={type(error).__name__} {status}".rstrip())
        return 1
    print(f"backup status=ok object={name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
