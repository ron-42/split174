"""Runs the agents on the hand-labelled pull requests and writes the report.

make eval           held-out set, three runs, plus the token comparison on the tuning set
make eval TUNING=1  tuning set only, one run, for working on prompts
--replay            scores the saved answers again, without calling a model
"""

import argparse
import asyncio
import json
import os
from collections import Counter
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from app.agents.base import AgentFailed, cost_of
from app.agents.checker import make_checker
from app.agents.classifier import make_classifier
from app.core.pack import build_pack
from app.core.reconcile import reconcile
from app.models import WorkItem
from app.rules import RULES_VERSION
from evals.data import GOLDEN, HERE, confirm, load_item, read_lines
from evals.score import (
    COSTLY,
    Outcome,
    compare_packs,
    is_dangerous,
    same_across_runs,
    score,
    title_baseline,
)

OUTPUTS, LATEST, REPORT = HERE / "outputs.json", HERE / "latest.json", HERE / "report.md"
TOKENS = Path(os.environ.get("EXPERIMENTS_DIR", HERE.parent.parent / "experiments")) / "tokens.md"
RECORDED = HERE.parent / "app" / "sample" / "recorded.json"
RUNS, AT_ONCE = 3, 5
NEEDED = {"tuning": 20, "held_out": 30}


async def judge(row: dict, item: WorkItem, classifier, checker, run: int) -> Outcome:
    """The same path the app takes: B, then C on costly buckets, then the rules in code."""
    verdicts, usages, failure = [], [], ""
    for agent in filter(None, (classifier, checker)):
        try:
            reply = await agent.check(item)
        except AgentFailed as error:
            failure = error.kind
            usages.append((agent.model, error.usage))
            break
        verdicts.append(reply.content)
        usages.append((agent.model, reply.usage))
        if reply.content.bucket not in COSTLY:
            break
    first, second = [*verdicts, None, None][:2]
    decision = reconcile(item, first, second)
    return Outcome(
        id=item.id, label=row["label"], run=run, title=item.title, url=item.url,
        first=first.bucket if first else None, second=second.bucket if second else None,
        final=decision.bucket, asked=decision.bucket == "unclear", reason=decision.reason,
        failure=failure, first_input=usages[0][1].first_input,
        tokens=dict(sum((Counter(u.tokens) for _, u in usages), Counter())),
        cost=float(sum(cost_of(model, u.tokens) or 0 for model, u in usages)),
        seconds=sum(u.seconds for _, u in usages),
    )  # fmt: skip


async def judge_all(rows: list[dict], classifier, checker, runs: int = 1) -> list[Outcome]:
    limit = asyncio.Semaphore(AT_ONCE)

    async def one(row: dict, run: int) -> Outcome:
        async with limit:
            outcome = await judge(row, load_item(row), classifier, checker, run)
        print(".", end="", flush=True)
        return outcome

    return await asyncio.gather(*(one(row, run) for run in range(runs) for row in rows))


def build_report(saved: dict) -> dict:
    outcomes = [Outcome(**row) for row in saved["outcomes"]]
    first_run = [o for o in outcomes if o.run == 0]
    packs = {name: [Outcome(**o) for o in rows] for name, rows in saved["packs"].items()}
    recorded = json.loads(RECORDED.read_text()) if RECORDED.exists() else {}
    wrong = [o for o in first_run if o.final not in (o.label, "unclear")]
    return {
        "available": True,
        **{name: saved[name] for name in ("at", "split", "models", "rules_version", "runs")},
        "app": score([(o.label, o.final) for o in first_run]),
        "classifier_alone": score([(o.label, o.first or "unclear") for o in first_run]),
        "title_says_fix": score([(o.label, title_baseline(o.title)) for o in first_run]),
        "every_run_dangerous": [
            sum(is_dangerous(o.label, o.final) for o in outcomes if o.run == run)
            for run in range(saved["runs"])
        ],
        "same_across_runs": same_across_runs(outcomes),
        "quotes_rejected": sum(o.failure == "bad_quote" for o in outcomes),
        "failed_checks": sum(bool(o.failure) for o in outcomes),
        "checks": len(outcomes),
        "cost_per_item": sum(o.cost for o in outcomes) / len(outcomes),
        "seconds_per_item": sum(o.seconds for o in outcomes) / len(outcomes),
        "invoice": {name: recorded[name] for name in ("cost", "seconds", "at")}
        if recorded.get("mode") == "live"
        else None,
        "packs": compare_packs(packs["full"], packs["small"]) if packs else None,
        "wrong": [
            {name: getattr(o, name) for name in ("title", "url", "label", "final", "reason")}
            | {"dangerous": is_dangerous(o.label, o.final)}
            for o in sorted(wrong, key=lambda o: not is_dangerous(o.label, o.final))
        ],
    }


def write_reports(report: dict) -> None:
    LATEST.write_text(json.dumps(report, indent=1) + "\n")

    def share(part: int, whole: int) -> str:
        return f"{part} of {whole} ({part / whole:.0%})" if whole else "none to check"

    def row(name: str, s: dict) -> str:
        return (
            f"| {name} | {share(s['dangerous'], s['could_be_dangerous'])} "
            f"| {share(s['right'], s['total'])} | {share(s['decided'], s['total'])} |"
        )

    app, same = report["app"], report["same_across_runs"]
    lines = [
        "# Accuracy",
        "",
        f"Measured {report['at'][:10]} on {app['total']} hand-labelled pull requests "
        f"({report['split'].replace('_', '-')} set). Models: {', '.join(report['models'])}.",
        "",
        "A dangerous error is new software that the app calls maintenance or other work.",
        "",
        "| Approach | Dangerous errors | Right | Decided without a question |",
        "| --- | --- | --- | --- |",
        row("Split174", app),
        row("Classifier alone", report["classifier_alone"]),
        row('Title says "fix"', report["title_says_fix"]),
        "",
        "| Hand label | Right |",
        "| --- | --- |",
        *(
            f"| {bucket.replace('_', ' ')} | {share(n['right'], n['total'])} |"
            for bucket, n in app["per_bucket"].items()
        ),
        "",
        f"- Same answer in all {report['runs']} runs: {share(same['same'], same['total'])}",
        f"- Dangerous errors in each run: {report['every_run_dangerous']}",
        f"- Checks thrown out because a quote wasn't in the source: {report['quotes_rejected']} "
        f"of {report['checks']}. Every quote the app shows was found word for word by code.",
        f"- Cost per pull request: ${report['cost_per_item']:.4f}, "
        f"{report['seconds_per_item']:.1f} seconds of model time",
        "",
        "## Wrong answers",
        "",
        *(
            f"- {'**Dangerous.** ' if w['dangerous'] else ''}[{w['title']}]({w['url']}): "
            f"labelled {w['label']}, the app said {w['final']}. {w['reason']}"
            for w in report["wrong"]
        ),
    ]
    REPORT.write_text("\n".join(lines) + "\n")
    if packs := report["packs"]:
        TOKENS.parent.mkdir(exist_ok=True)
        TOKENS.write_text(_tokens_report(packs, share))


def _tokens_report(packs: dict, share) -> str:
    def row(name: str, side: dict) -> str:
        return (
            f"| {name} | {side['input_tokens']:,} | {side['median_input_tokens']:,.0f} "
            f"| {side['cached_tokens']:,} | {share(side['right'], side['total'])} "
            f"| {share(side['dangerous'], side['could_be_dangerous'])} |"
        )

    return "\n".join([
        "# Fewer tokens on the first check",
        "",
        "Input tokens of the classifier's first call, read from the run's own metrics. Same "
        "pull requests, same model. Only the amount of evidence changed.",
        "",
        "| Evidence | Input tokens | Median | Cached | Right | Dangerous errors |",
        "| --- | --- | --- | --- | --- | --- |",
        row("Full pull request", packs["full"]),
        row("Small pack", packs["small"]),
        "",
        f"Total reduction: {packs['total_reduction']:.0%}. "
        f"Median per pull request: {packs['median_reduction']:.0%}.",
        "",
        "Caching is not a reduction, so cached tokens are counted in the input and shown apart.",
        "",
        "The small pack makes no more dangerous errors, so it can ship. Set EVIDENCE_PACK=small."
        if packs["ships"]
        else "The small pack makes more dangerous errors, so it does not ship.",
        "",
    ])  # fmt: skip


def estimate(rows: list[dict], runs: int, model: str) -> float:
    """Dollars, on the high side: four characters to a token and 1,500 tokens of output."""
    size = sum(len(build_pack(load_item(row), "full")) // 4 + 2500 for row in rows)
    tokens = {"input": size, "output": 1500 * len(rows), "cache_read": 0, "cache_write": 0}
    return float(cost_of(model, tokens) or 0) * runs


async def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--replay", action="store_true")
    options.add_argument("--tuning", action="store_true")
    chosen = options.parse_args()
    if chosen.replay:
        if not OUTPUTS.exists():
            print("No saved answers yet, so there is nothing to replay.")
            return
        write_reports(build_report(json.loads(OUTPUTS.read_text())))
        return

    golden = read_lines(GOLDEN)
    sets = {split: [row for row in golden if row["split"] == split] for split in NEEDED}
    for split, needed in NEEDED.items():
        if len(sets[split]) < needed and not (chosen.tuning and split == "held_out"):
            raise SystemExit(
                f"The {split.replace('_', '-')} set has {len(sets[split])} labels and needs "
                f"{needed}. Label more with: make label"
            )
    token = os.environ.get("GITHUB_TOKEN", "")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("This needs ANTHROPIC_API_KEY in .env.")
    classifier, checker = make_classifier(token), make_checker(token)
    split, runs = ("tuning", 1) if chosen.tuning else ("held_out", RUNS)
    rows = sets[split]
    dollars = sum(estimate(rows, runs, agent.model) for agent in (classifier, checker))
    if not chosen.tuning:
        dollars += 2 * estimate(sets["tuning"], 1, classifier.model)
    confirm(f"This calls paid models. Estimated cost: up to ${dollars:.2f}.")

    outcomes = await judge_all(rows, classifier, checker, runs)
    if chosen.tuning:
        print()
        for outcome in outcomes:
            mark = "ok   " if outcome.final == outcome.label else "WRONG"
            print(mark, outcome.id, f"label {outcome.label}, app {outcome.final}:", outcome.title)
        return
    packs = {
        size: await judge_all(sets["tuning"], make_classifier(token, size), None)
        for size in ("full", "small")
    }
    saved = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": split,
        "runs": runs,
        "models": [classifier.model, checker.model],
        "rules_version": RULES_VERSION,
        "outcomes": [asdict(replace(o, cost=round(o.cost, 6))) for o in outcomes],
        "packs": {name: [asdict(o) for o in found] for name, found in packs.items()},
    }
    OUTPUTS.write_text(json.dumps(saved, indent=1))
    write_reports(build_report(saved))
    print(f"\nReport written to {REPORT}")


if __name__ == "__main__":
    asyncio.run(main())
