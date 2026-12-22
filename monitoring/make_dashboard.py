"""Writes grafana/dashboards/split174.json. Run: python3 monitoring/make_dashboard.py

The dashboard is long JSON, so it is made from this short list of questions and queries.
"""

import json
from pathlib import Path

OUT = Path(__file__).parent / "grafana" / "dashboards" / "split174.json"
SOURCE = {"type": "prometheus", "uid": "prometheus"}
GREYS = ["#f5f5f5", "#8a8a8a", "#d4d4d4", "#5c5c5c", "#b0b0b0", "#737373"]
M = 'mode="$mode"'
DAY = "[24h]"


def over(part: str, whole: str) -> str:
    """A share, or nothing at all when there is nothing to divide by."""
    return f"{part} / ({whole} > 0)"


def slowest(name: str, share: float, by: str = "") -> str:
    group = f"sum by (le{by}) (rate(split174_{name}_bucket{{{M}}}[$__range]))"
    return f"histogram_quantile({share}, {group})"


DONE = f'sum(increase(split174_runs_total{{status="done",{M}}}{DAY}))'
ENDED = f'sum(increase(split174_runs_total{{status=~"done|failed",{M}}}{DAY}))'
ITEMS = f"sum(increase(split174_items_total{{{M}}}{DAY}))"
COST = f"sum(increase(split174_cost_usd_total{{{M}}}{DAY}))"

# (question, [(title, unit, kind, width, [(query, legend)])])
ROWS = [
    ("Is it working?", [
        ("API", "updown", "stat", 4, [('up{job="split174"}', "API")]),
        ("Runs in 24 hours", "short", "stat", 5, [(f"round({ENDED})", "Runs")]),
        ("Finished without failing", "percentunit", "stat", 5, [(over(DONE, ENDED), "Success")]),
        ("Active alerts", "short", "stat", 4,
         [('count(ALERTS{alertstate="firing"}) or vector(0)', "Alerts")]),
        ("Failures by cause", "short", "bargauge", 6,
         [(f"round(sum by (cause) (increase(split174_failures_total{{{M}}}{DAY})))",
           "{{cause}}")]),
    ]),
    ("Is it fast?", [
        ("Run time", "s", "timeseries", 10,
         [(slowest("run_seconds", 0.5), "Median"), (slowest("run_seconds", 0.95), "Slowest 5%")]),
        ("Waiting in line", "short", "timeseries", 5,
         [("split174_queue_depth", "Waiting"), ("split174_runs_active", "Running")]),
        ("Time per agent call, median", "s", "bargauge", 9,
         [(slowest("agent_seconds", 0.5, ", agent"), "{{agent}}")]),
    ]),
    ("What does it cost?", [
        ("Cost per invoice", "currencyUSD", "stat", 5, [(over(COST, DONE), "Cost")]),
        ("Cost in 24 hours", "currencyUSD", "stat", 5, [(COST, "Cost")]),
        ("Tokens per agent", "short", "bargauge", 9,
         [(f"round(sum by (agent) (increase(split174_tokens_total{{{M}}}{DAY})))", "{{agent}}")]),
        ("Input read from cache", "percentunit", "stat", 5,
         [(over(f'sum(increase(split174_tokens_total{{kind="cache_read",{M}}}{DAY}))',
                f'sum(increase(split174_tokens_total{{kind!="output",{M}}}{DAY}))'), "Cached")]),
    ]),
    ("Can I trust the answers?", [
        ("The two checks disagree", "percentunit", "stat", 5,
         [(over(f"sum(increase(split174_disagreements_total{{{M}}}{DAY}))",
ITEMS), "Disagree")]),
        ("Sent to the contractor", "percentunit", "stat", 5,
         [(over(f'sum(increase(split174_items_total{{bucket="unclear",{M}}}{DAY}))', ITEMS),
           "Asked")]),
        ("Made-up quotes rejected", "short", "stat", 5,
         [(f"round(sum(increase(split174_quotes_rejected_total{{{M}}}{DAY})))", "Rejected")]),
        ("Where the work went", "short", "bargauge", 9,
         [(f"round(sum by (bucket) (increase(split174_items_total{{{M}}}{DAY})))", "{{bucket}}")]),
    ]),
    ("Is anyone waiting?", [
        ("Messages without a reply", "short", "stat", 8, [("split174_inbox_open", "Open")]),
        ("Oldest one has waited", "s", "stat", 8,
         [("split174_inbox_oldest_seconds and on () (split174_inbox_open > 0)", "Waiting")]),
        ("Live views open", "short", "stat", 8, [("split174_sse_clients", "Open")]),
    ]),
]  # fmt: skip


def panel(number: int, spec: tuple, x: int, y: int) -> dict:
    title, unit, kind, width, queries = spec
    updown = {"0": {"text": "✕ Down"}, "1": {"text": "✓ Up"}}
    defaults = {
        "unit": "none" if unit == "updown" else unit,
        "noValue": "No data yet",
        "color": {"mode": "fixed", "fixedColor": GREYS[0]},
        **({"min": 0} if kind != "stat" else {}),
        "mappings": [{"type": "value", "options": updown}] if unit == "updown" else [],
    }
    options = {
        "stat": {"graphMode": "none", "colorMode": "none", "textMode": "value"},
        "bargauge": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": False},
        "timeseries": {"legend": {"displayMode": "list", "placement": "bottom"}},
    }[kind]
    if kind != "timeseries":
        options["reduceOptions"] = {"calcs": ["lastNotNull"], "values": False}
    overrides = [
        {
            "matcher": {"id": "byFrameRefID", "options": chr(65 + n)},
            "properties": [
                {"id": "color", "value": {"mode": "fixed", "fixedColor": GREYS[n]}},
                {"id": "custom.lineStyle", "value": {"fill": "dash" if n else "solid"}},
            ],
        }
        for n in range(len(queries))
    ]
    return {
        "id": number,
        "type": kind,
        "title": title,
        "datasource": SOURCE,
        "gridPos": {"x": x, "y": y, "w": width, "h": 7},
        "fieldConfig": {
            "defaults": defaults,
            "overrides": overrides if kind == "timeseries" else [],
        },
        "options": options,
        "targets": [
            {
                "refId": chr(65 + n),
                "expr": expr,
                "legendFormat": legend,
                "datasource": SOURCE,
                "instant": kind != "timeseries",
                "range": kind == "timeseries",
            }
            for n, (expr, legend) in enumerate(queries)
        ],
    }


def build() -> dict:
    panels, y = [], 0
    for question, specs in ROWS:
        place = {"x": 0, "y": y, "w": 24, "h": 1}
        panels.append({"id": len(panels) + 1, "type": "row", "title": question, "gridPos": place,
                       "collapsed": False, "panels": []})  # fmt: skip
        x = 0
        for spec in specs:
            panels.append(panel(len(panels) + 1, spec, x, y + 1))
            x += spec[3]
        y += 8
    return {
        "uid": "split174",
        "title": "Split174",
        "schemaVersion": 41,
        "refresh": "10s",
        "time": {"from": "now-6h", "to": "now"},
        "templating": {
            "list": [
                {
                    "name": "mode",
                    "label": "Runs",
                    "type": "custom",
                    "query": "live,test",
                    "current": {"text": "live", "value": "live", "selected": True},
                    "options": [
                        {"text": mode, "value": mode, "selected": mode == "live"}
                        for mode in ("live", "test")
                    ],
                }
            ]
        },
        "panels": panels,
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=1) + "\n")
