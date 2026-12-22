"""Numbers for the Ops page, straight from the database, so it works without Prometheus."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median

from app.db import Store


def _percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank: the smallest value with at least this share at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -int(-share * len(ordered) // 1) - 1))]


def alerts(store: Store, mode: str, health: dict, budget: Decimal) -> list[dict]:
    """The same conditions as monitoring/alerts.yml, so both agree on what is wrong."""
    hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    ended = store.rows(
        "SELECT status, id, error ->> 'cause' AS cause FROM cases"
        " WHERE mode = :mode AND finished_at > :since AND status IN ('done', 'failed')",
        mode=mode, since=hour_ago,
    )  # fmt: skip
    found = []
    # Someone uploading the wrong file is not a problem with the service.
    failed = sum(row["status"] == "failed" and row["cause"] != "bad_input" for row in ended)
    if len(ended) >= 5 and failed / len(ended) > 0.1:
        found.append({
            "name": "Runs failing",
            "what": f"{failed} of {len(ended)} runs failed in the last hour.",
            "effect": "Contractors can't finish their splits.",
            "check": "Look at the failures below. If they share a cause, start there.",
        })  # fmt: skip
    if health["waiting"] and not health["running"]:
        found.append({
            "name": "Queue stuck",
            "what": f"{health['waiting']} cases are waiting and nothing is running.",
            "effect": "New splits never start.",
            "check": "Restart the api container. Waiting cases can be retried.",
        })  # fmt: skip
    done = [row["id"] for row in ended if row["status"] == "done"]
    if done:
        average = sum(map(store.case_cost, done)) / len(done)
        if average > budget:
            found.append({
                "name": "Cost too high",
                "what": f"Invoices cost ${average:.2f} on average, above the ${budget} budget.",
                "effect": "Users notice nothing, but each split costs too much to run.",
                "check": "Look at tokens per agent below for the one that grew.",
            })  # fmt: skip
    rejected = store.rows(
        "SELECT COUNT(*) AS n FROM audit WHERE mode = :mode AND outcome = 'bad_quote' AND at > :s",
        mode=mode, s=hour_ago,
    )[0]["n"]  # fmt: skip
    if rejected > 3:
        found.append({
            "name": "Bad quotes",
            "what": f"{rejected} quotes in the last hour weren't in the source.",
            "effect": "Those items became questions, so contractors have more to answer.",
            "check": "See whether a prompt or a model changed.",
        })  # fmt: skip
    return found


def ops_view(store: Store, mode: str, health: dict, budget: Decimal) -> dict:
    cases = store.rows("SELECT id, status, work_seconds FROM cases WHERE mode = :m", m=mode)
    done = [case for case in cases if case["status"] == "done"]
    failed = [case for case in cases if case["status"] == "failed"]
    seconds = [case["work_seconds"] for case in done]
    costs = [store.case_cost(case["id"]) for case in done]
    agents = store.rows(
        "SELECT agent, model, COUNT(*) AS calls, SUM(input_tokens) AS input,"
        " SUM(output_tokens) AS output, SUM(cache_read_tokens) AS cache_read,"
        " SUM(cache_write_tokens) AS cache_write, SUM(outcome != 'ok') AS failed"
        " FROM audit WHERE agent != '' AND mode = :m GROUP BY agent, model ORDER BY agent",
        m=mode,
    )
    # Counted from what each case decided, so answers from the cache count on both sides.
    checked_twice, disagreed = store.rows(
        "SELECT (SELECT COUNT(*) FROM cases, json_each(work, '$.second') AS checked"
        " WHERE mode = :m AND checked.type != 'null') AS checked,"
        " (SELECT COUNT(*) FROM cases, json_each(work, '$.decisions') AS decided"
        " WHERE mode = :m AND decided.value ->> 'disagreed') AS disagreed",
        m=mode,
    )[0].values()
    failures = store.rows(
        "SELECT id, finished_at, error ->> 'text' AS text, error ->> 'next' AS next,"
        " error ->> 'step' AS step FROM cases WHERE status = 'failed' AND mode = :m"
        " ORDER BY finished_at DESC LIMIT 10",
        m=mode,
    )
    ended = len(done) + len(failed)
    return {
        "mode": mode,
        "health": health,
        "alerts": alerts(store, mode, health, budget),
        "runs": {
            "total": len(cases),
            "done": len(done),
            "failed": len(failed),
            "waiting_for_review": sum(case["status"] == "needs_review" for case in cases),
        },
        "success_rate": len(done) / ended if ended else None,
        "seconds_median": median(seconds) if seconds else None,
        "seconds_p95": _percentile(seconds, 0.95),
        "cost_per_invoice": str(sum(costs) / len(costs)) if costs else None,
        "agents": agents,
        "checked_twice": checked_twice,
        "disagreed": disagreed,
        "failures": failures,
        "inbox_open": store.rows("SELECT COUNT(*) AS n FROM inbox WHERE status = 'open'")[0]["n"],
    }
