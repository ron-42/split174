"""A second, throwaway copy of the stack, so checks never touch your cases or your keys."""

import json
import os
import subprocess
import urllib.request

ANSWERS = {
    "bucket:PR-46": {"choice": "new_software"},
    "hours:T10": {
        "choice": "hours",
        "hours": {"PR-47/new_software": "8", "PR-47/maintenance": "4"},
    },
}


class Copy:
    def __init__(self, name: str, port: int, **env: str):
        self.port = port
        self.env = os.environ | env | {
            "COMPOSE_PROJECT_NAME": name,
            "COMPOSE_FILE": "docker-compose.yml:compose.check.yml",
            "WEB_BIND": "127.0.0.1",
            "WEB_PORT": str(port),
            "BASE_URL": f"http://localhost:{port}",
        }  # fmt: skip

    def compose(self, *command: str, check: bool = True, **env: str) -> str:
        done = subprocess.run(
            ["docker", "compose", *command], env=self.env | env, capture_output=True, text=True
        )
        if check and done.returncode:
            raise SystemExit(f"docker compose {' '.join(command)} failed:\n{done.stderr[-3000:]}")
        return done.stdout

    def remove(self) -> None:
        """Only ever deletes this copy's own data."""
        self.compose("--profile", "*", "down", "--volumes", check=False)

    def call(self, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"http://localhost:{self.port}/api{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        return json.load(urllib.request.urlopen(request, timeout=20))
