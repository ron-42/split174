"""Checks the running stack from outside, through port 8080. Standard library only."""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = f"http://localhost:{os.environ.get('WEB_PORT', '8080')}"
LIST_ROUTES = (
    "import urllib.request as u;"
    "print(u.urlopen('http://127.0.0.1:8000/openapi.json').read().decode())"
)


def status(path: str, method: str = "GET") -> int:
    request = urllib.request.Request(BASE + path, method=method)
    try:
        return urllib.request.urlopen(request, timeout=10).status
    except urllib.error.HTTPError as error:
        return error.code


def in_api(*command: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", "exec", "-T", "api", *command], capture_output=True, text=True
    )


def main() -> int:
    schema = json.loads(in_api("python", "-c", LIST_ROUTES).stdout)
    private = [
        (path.replace("{", "").replace("}", ""), method.upper())
        for path, methods in schema["paths"].items()
        if not path.startswith("/api/")
        for method in methods
    ]
    private = [route for route in private if route[0] != "/"]  # "/" is the app itself
    private += [(p, "GET") for p in ("/metrics", "/docs", "/redoc", "/openapi.json", "/api")]
    private += [
        (p, "GET") for p in ("/api/../workflows", "/api/%2e%2e/workflows", "/api/..%2fworkflows")
    ]

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda route: status(*route), private))
    leaks = [(route, code) for route, code in zip(private, codes, strict=True) if code != 404]

    checks = {
        "the app page opens": status("/") == 200,
        "health answers through Caddy": status("/api/health") == 200,
        f"all {len(private)} private routes return 404": len(private) > 20 and not leaks,
        "the api container is not root": in_api("id", "-u").stdout.strip() == "10001",
        "code in the api container is read-only": in_api("touch", "/srv/x").returncode != 0,
        "/data is writable": in_api("sh", "-c", "touch /data/tmp/x && rm /data/tmp/x").returncode
        == 0,
        "git is installed for the release check": in_api("git", "--version").returncode == 0,
        "exactly one server process": in_api("sh", "-c", "cat /proc/[0-9]*/comm")
        .stdout.split()
        .count("uvicorn")
        == 1,
    }
    for name, passed in checks.items():
        print("PASS" if passed else "FAIL", name)
    for leak in leaks:
        print("     leaked:", leak)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
