"""Breaks the app on purpose and checks that it fails well. Writes experiments/chaos.md.

For each fault: do cases end in the right state, does the right alert fire, does the app
recover? Runs on its own copy of the stack with its own Prometheus and Grafana. Takes a few
minutes, because real alerts need real time.
"""

import json
import secrets
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote

from copy_of_stack import ANSWERS, Copy

FAULTS = {
    "model_timeout": ("failed", "timeout", "Runs failing"),
    "bad_output": ("failed", "bad_output", "Bad quotes"),
    "github_down": ("failed", "github", "Runs failing"),
    "slow_model": ("needs_review", None, None),
}
rows: list[tuple[str, str, bool]] = []
posted: list[str] = []


def note(fault: str, what: str, passed: bool) -> None:
    rows.append((fault, what, passed))
    print("PASS" if passed else "FAIL", f"{fault}: {what}", flush=True)


class Slack(BaseHTTPRequestHandler):
    """Stands in for a Slack webhook."""

    def do_POST(self):
        posted.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_):
        pass


def ask_prometheus(copy: Copy, query: str) -> list[dict]:
    url = f"http://localhost:9090/api/v1/query?query={quote(query)}"
    reply = copy.compose("exec", "-T", "prometheus", "wget", "-qO-", url)
    return json.loads(reply)["data"]["result"]


def until(question, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if question():
            return True
        time.sleep(1)
    return False


def firing(copy: Copy, name: str) -> bool:
    return bool(ask_prometheus(copy, f'ALERTS{{alertname="{name}",alertstate="firing"}}'))


def start_case(copy: Copy) -> str:
    """New wording each time, so the cache can't answer."""
    sample = copy.call("/sample")
    log = sample["timelog_csv"]
    for words in ("returns flow", "store team", "store manager"):
        log = log.replace(words, f"{words} ({time.time_ns()})")
    case_id = copy.call("/cases", sample | {"timelog_csv": log})["id"]
    copy.call(f"/cases/{case_id}/run", {})
    return case_id


def ended(copy: Copy, cases: list[str], status: str, seconds: float = 60) -> bool:
    return until(lambda: all(copy.call(f"/cases/{c}")["status"] == status for c in cases), seconds)


def restart(copy: Copy, fault: str = "") -> None:
    copy.compose("up", "--detach", "--wait", "api", FAULT=fault)
    # The new process has to be seen at zero before its counters go up.
    until(lambda: ask_prometheus(copy, "split174_queue_depth offset 1s"), 30)
    time.sleep(11)


def try_fault(copy: Copy, fault: str) -> None:
    status, cause, alert = FAULTS[fault]
    restart(copy, fault)
    cases = [start_case(copy) for _ in range(6 if alert else 2)]
    note(fault, f"every case ends as {status}", ended(copy, cases, status))
    if not alert:
        return
    error = copy.call(f"/cases/{cases[0]}")["error"]
    said = f"the case says why: {error['text']}"
    note(fault, said, error["cause"] == cause and bool(error["next"]))
    note(fault, f'the "{alert}" alert fires', until(lambda: firing(copy, alert), 45))
    restart(copy)
    copy.call(f"/cases/{cases[0]}/run", {})
    note(fault, "Retry works once the fault is gone", ended(copy, cases[:1], "needs_review"))


def check_dashboard(copy: Copy) -> None:
    text = Path("monitoring/grafana/dashboards/split174.json").read_text()
    empty = []
    for panel in json.loads(text)["panels"]:
        for target in panel.get("targets", []):
            query = target["expr"].replace("$mode", "test").replace("$__range", "1h")
            if not ask_prometheus(copy, query):
                empty.append(panel["title"])
    note("dashboard", f"every panel has data{f', except {empty}' if empty else ''}", not empty)


def main() -> int:
    slack = HTTPServer(("0.0.0.0", 0), Slack)
    threading.Thread(target=slack.serve_forever, daemon=True).start()
    copy = Copy(
        "split174-chaos", 8082, GRAFANA_PORT="3001", STANDIN_SECONDS="0.2",
        GRAFANA_PASSWORD=secrets.token_urlsafe(16),
        ALERT_WEBHOOK_URL=f"http://host.docker.internal:{slack.server_port}/",
    )  # fmt: skip
    copy.remove()
    began = datetime.now()
    try:
        copy.compose("--profile", "monitoring", "up", "--build", "--detach", "--wait")
        for fault in FAULTS:
            try_fault(copy, fault)
        restart(copy)
        case_id = start_case(copy)
        ended(copy, [case_id], "needs_review")
        copy.call(f"/cases/{case_id}/review", {"answers": ANSWERS, "approve": True})
        ended(copy, [case_id], "done")
        token = copy.call(f"/cases/{case_id}/share", {"active": True})["token"]
        copy.call(f"/share/{token}/ask", {"question": "Should I file this?"})
        time.sleep(12)
        check_dashboard(copy)
        metrics = copy.compose(
            "exec", "-T", "api", "python", "-c",
            "import urllib.request as u;print(u.urlopen('http://localhost:8000/metrics').read().decode())",
        )  # fmt: skip
        private = [case_id, "Harbor", "harbor-shop", "PR-4", token]
        note("metrics", "no client, case, repo or link in them",
             "split174_runs_total" in metrics
             and not any(word in metrics for word in private))  # fmt: skip
        note("alerts", "they reach the Slack webhook",
             until(lambda: any("Runs failing" in p and "$" not in p
                               for p in posted), 60))  # fmt: skip

        copy.compose("stop", "api")
        stopped = time.monotonic()
        note("api stopped", "\"API down\" fires within 2 minutes",
             until(lambda: firing(copy, "API down"), 120))  # fmt: skip
        print(f"     after {time.monotonic() - stopped:.0f} seconds")
        copy.compose("start", "api")
        copy.compose("stop", "prometheus", "grafana")
        up = until(lambda: "healthy" in copy.compose("ps", "api"), 30)
        note("monitoring stopped", "the app doesn't notice",
             up and ended(copy, [start_case(copy)], "needs_review"))  # fmt: skip
    finally:
        copy.remove()
        slack.shutdown()

    table = [f"| {fault} | {what} | {'yes' if ok else '**no**'} |" for fault, what, ok in rows]
    Path("experiments").mkdir(exist_ok=True)
    Path("experiments/chaos.md").write_text("\n".join([
        "# Breaking it on purpose",
        "",
        f"Last run {began:%d %B %Y, %H:%M}, with stand-in agents. Run it again with `make chaos`.",
        "",
        "| Fault | What should happen | Did it? |",
        "| --- | --- | --- |",
        *table,
        "",
    ]))  # fmt: skip
    return 0 if all(ok for _, _, ok in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
