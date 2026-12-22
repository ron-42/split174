"""Copies the database while the app is running, then checks that the copy opens."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

COPY = """
import os, sqlite3, sys
from contextlib import closing
with closing(sqlite3.connect("/data/split174.db")) as live, \
        closing(sqlite3.connect("/data/tmp/backup.db")) as copy:
    live.backup(copy)
sys.stdout.buffer.write(open("/data/tmp/backup.db", "rb").read())
os.remove("/data/tmp/backup.db")
"""


def main() -> int:
    out = Path("backups") / f"split174-{datetime.now():%Y%m%d-%H%M%S}.db"
    with out.open("wb") as file:
        done = subprocess.run(
            ["docker", "compose", "exec", "-T", "api", "python", "-c", COPY], stdout=file
        )
    if done.returncode:
        out.unlink()
        return done.returncode
    out.chmod(0o600)
    with closing(sqlite3.connect(out)) as copy:
        healthy = copy.execute("PRAGMA integrity_check").fetchone()[0]
        cases = copy.execute("SELECT COUNT(*) FROM cases").fetchone()[0]
    print(f"Saved {out} ({cases} cases, check: {healthy})")
    return 0 if healthy == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
