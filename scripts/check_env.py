"""Stops a command early when .env is missing something it needs."""

import sys
from pathlib import Path


def read_env() -> dict[str, str]:
    rows = (row.strip() for row in Path(".env").read_text().splitlines())
    return dict(row.split("=", 1) for row in rows if "=" in row and not row.startswith("#"))


def main() -> None:
    env = read_env()
    if sys.argv[1:] == ["monitoring"] and env.get("GRAFANA_PASSWORD", "") in ("", "admin"):
        sys.exit('Set GRAFANA_PASSWORD in .env first. It can\'t be empty or "admin".')


if __name__ == "__main__":
    main()
