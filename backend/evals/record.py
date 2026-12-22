"""Runs the sample case from start to finish and saves it for the public demo.

Run: make record. In live mode this calls paid models, and asks first.
"""

import asyncio
import json
import tempfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from app import views
from app.api import DEMO
from app.config import Settings
from app.db import Store, make_db
from app.main import make_tools
from app.models import Answer, Question
from app.runner import Runner
from app.sample import sample_case
from app.steps import Steps
from app.workflow import build_workflow
from evals.data import confirm

# What the sample contractor would say. Any other question is left for the CPA.
KNOWN = {
    "bucket:PR-46": Answer(choice="new_software"),
    "hours:T10": Answer(
        choice="hours", hours={"PR-47/new_software": "8", "PR-47/maintenance": "4"}
    ),
}


def answer(question: Question) -> Answer:
    known = KNOWN.get(question.id)
    parts = {part.id for part in question.parts}
    if known and set(known.hours) == parts:
        return known
    return Answer(choice="needs_review")


async def wait_for(store: Store, case_id: str, status: str) -> None:
    while (row := store.get(case_id)).status != status:
        if row.status == "failed":
            raise SystemExit(f"The run failed: {row.error['text']}")
        await asyncio.sleep(0.2)


async def main() -> None:
    settings = Settings.from_env()
    if settings.mode == "live":
        confirm("This runs the sample case on paid models. It should cost well under $1.")
    with tempfile.TemporaryDirectory() as folder:
        settings = replace(settings, data_dir=Path(folder))
        db = make_db(str(settings.data_dir / "split174.db"))
        store = Store(db.db_engine)
        tools, _ = make_tools(settings, store)
        runner = Runner(build_workflow(db, Steps(tools)), tools)
        case = sample_case("recorded")
        store.create_case(case, mode=settings.mode, is_sample=True)
        runner.start(case.id)
        await wait_for(store, case.id, "needs_review")
        waiting = store.get(case.id)
        runner.finish(case.id, {q.id: answer(q) for q in waiting.questions})
        await wait_for(store, case.id, "done")
        await runner.stop()
        row = store.get(case.id)
        recorded = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "mode": settings.mode,
            "models": sorted({a.model for a in (tools.classifier, tools.checker, tools.writer)}),
            "cost": str(store.case_cost(case.id)),
            "seconds": round(row.work_seconds, 1),
            "events": store.events_after(case.id, 0, 1000),
            "view": views.client_view(row, []),
        }
    DEMO.write_text(json.dumps(recorded, indent=1) + "\n")
    print(f"Saved a {settings.mode} run to {DEMO}")


if __name__ == "__main__":
    asyncio.run(main())
