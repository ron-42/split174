"""Puts a backup back after the data was lost. Refuses if there is already a database."""

import subprocess
import sys
from pathlib import Path

WRITE = """
import sys
try:
    out = open("/data/split174.db", "xb")
except FileExistsError:
    sys.exit("There is already a database here, so nothing was changed.")
out.write(sys.stdin.buffer.read())
"""


def main() -> int:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        sys.exit("Say which backup: make restore FILE=backups/<name>.db")
    with open(sys.argv[1], "rb") as backup:
        return subprocess.run(
            ["docker", "compose", "run", "--rm", "-T", "--no-deps", "api", "python", "-c", WRITE],
            stdin=backup,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
