"""Every Prometheus metric, in one place.

Never label with a case id, client, repo, pull request or amount: that leaks private data
and slows Prometheus down. `mode` is "live" or "test", so test runs never look like real use.
"""

from prometheus_client import Counter, Gauge, Histogram

SECONDS = (0.5, 1, 2.5, 5, 10, 20, 40, 60, 120, 300, 600)

RUNS = Counter("split174_runs_total", "Finished runs", ["status", "mode"])
RUN_SECONDS = Histogram("split174_run_seconds", "Working time per run", ["mode"], buckets=SECONDS)
RUNS_ACTIVE = Gauge("split174_runs_active", "Cases running now")
QUEUE_DEPTH = Gauge("split174_queue_depth", "Cases waiting for a place")
FAILURES = Counter("split174_failures_total", "Failed runs by cause", ["cause", "mode"])

ITEMS = Counter("split174_items_total", "Work items decided", ["bucket", "decided_by", "mode"])
DISAGREEMENTS = Counter("split174_disagreements_total", "Agents B and C disagreed", ["mode"])
QUOTES_REJECTED = Counter("split174_quotes_rejected_total", "Quotes not in the source", ["mode"])

AGENT_CALLS = Counter(
    "split174_agent_calls_total", "Agent calls", ["agent", "model", "outcome", "mode"]
)
AGENT_SECONDS = Histogram(
    "split174_agent_seconds", "Time per agent call", ["agent", "mode"], buckets=SECONDS
)
TOKENS = Counter("split174_tokens_total", "Tokens used", ["agent", "model", "kind", "mode"])
COST = Counter("split174_cost_usd_total", "Dollars spent on models", ["agent", "model", "mode"])

COST_BUDGET = Gauge("split174_cost_budget_usd", "Cost per invoice that raises an alert")

SSE_CLIENTS = Gauge("split174_sse_clients", "Live views open")
INBOX_OPEN = Gauge("split174_inbox_open", "Inbox items waiting for a reply")
INBOX_OLDEST = Gauge("split174_inbox_oldest_seconds", "Age of the oldest open inbox item")

CAUSES = ("github", "ai_provider", "bad_key", "bad_output", "timeout", "bad_input", "bug")


def start_at_zero(mode: str) -> None:
    """Counters that don't exist yet break alert maths and leave dashboard panels empty."""
    for status in ("done", "failed", "cancelled", "interrupted"):
        RUNS.labels(status, mode)
    for cause in CAUSES:
        FAILURES.labels(cause, mode)
    RUN_SECONDS.labels(mode)
    DISAGREEMENTS.labels(mode)
    QUOTES_REJECTED.labels(mode)
