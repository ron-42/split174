"""Runs the sample case on the real stack, through port 8080, with stand-in agents.

It also stops the server in the middle of a run. Standard library only.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request

BASE = f"http://localhost:{os.environ.get('WEB_PORT', '8080')}/api"
ANSWERS = {
    "bucket:PR-46": {"choice": "new_software"},
    "hours:T10": {
        "choice": "hours",
        "hours": {"PR-47/new_software": "8", "PR-47/maintenance": "4"},
    },
}


def call(path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(request, timeout=20))


def read_events(case_id: str, last: str) -> list[tuple[float, dict]]:
    """Every event up to and including the one named `last`, with the time it arrived."""
    seen = []
    with urllib.request.urlopen(f"{BASE}/cases/{case_id}/events", timeout=40) as stream:
        for line in stream:
            if line.startswith(b"data: "):
                seen.append((time.monotonic(), json.loads(line[6:])))
                if seen[-1][1]["type"] in (last, "run.failed"):
                    return seen
    return seen


def wait_for(case_id: str, status: str) -> dict:
    for _ in range(300):
        view = call(f"/cases/{case_id}")
        if view["status"] == status:
            return view
        time.sleep(0.1)
    raise SystemExit(f"FAIL case stayed {view['status']}, expected {status}: {view['error']}")


def compose(*command: str) -> None:
    subprocess.run(["docker", "compose", *command], check=True, capture_output=True)


def start_sample() -> str:
    """A new wording each time, so the answers can't all come from the cache."""
    sample = call("/sample")
    stamp = f" (check {time.time_ns()})"
    log = sample["timelog_csv"]
    for words in ("returns flow", "store team", "store manager"):
        log = log.replace(words, words + stamp)
    case_id = call("/cases", sample | {"timelog_csv": log})["id"]
    call(f"/cases/{case_id}/run", {})
    return case_id


def main() -> int:
    checks = {}
    case_id = start_sample()
    events = read_events(case_id, "run.paused")
    done = [at for at, event in events if event["type"] == "item.done"]
    checks["11 items finish"] = len(done) == 11
    checks["events arrive one at a time through Caddy"] = done[-1] - done[0] > 0.5
    checks["every event once and in order"] = [e["seq"] for _, e in events] == list(
        range(1, len(events) + 1)
    )
    call(f"/cases/{case_id}/review", {"answers": ANSWERS, "approve": True})
    view = wait_for(case_id, "done")
    totals = view["result"]["totals"]
    checks["the split is 5,120 / 2,240 / 640"] = (
        totals["new_software"], totals["maintenance"], totals["other"]
    ) == ("5120.00", "2240.00", "640.00")  # fmt: skip

    cut = start_sample()
    wait_for(cut, "running")
    began = time.monotonic()
    compose("stop", "api")
    checks["the server stops within 30 seconds"] = time.monotonic() - began < 30
    compose("up", "--detach", "--wait", "api")
    checks["a run cut off by a stop is marked interrupted"] = (
        call(f"/cases/{cut}")["status"] == "interrupted"
    )
    call(f"/cases/{cut}/run", {})
    checks["retry finishes the interrupted run"] = bool(wait_for(cut, "needs_review"))
    checks["finished cases survive the restart"] = call(f"/cases/{case_id}")["status"] == "done"

    for name, passed in checks.items():
        print("PASS" if passed else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
