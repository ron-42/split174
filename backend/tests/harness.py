"""A whole backend in one object, with stand-in agents, for the workflow tests."""

import asyncio
import time
import uuid
from pathlib import Path

from app.agents.standin import StandInAgent, StandInWriter
from app.db import Store, make_db
from app.events import Events
from app.models import Answer
from app.runner import Runner
from app.sample import SampleSource, sample_case
from app.steps import Steps, Tools
from app.workflow import build_workflow

# How the sample contractor answers. Together they give the worked example: 64, 28 and 8 hours.
SAMPLE_ANSWERS = {
    "bucket:PR-46": Answer(choice="new_software"),
    "hours:T10": Answer(
        choice="hours", hours={"PR-47/new_software": "8", "PR-47/maintenance": "4"}
    ),
}


class Backend:
    def __init__(self, folder: Path, delay: float = 0, fault: str = "", source=None):
        self.db = make_db(str(folder / "split174.db"))
        self.store = Store(self.db.db_engine)
        self.events = Events(self.store)
        self.source = source or SampleSource.build(folder)
        self.classifier = StandInAgent("classifier", delay, fault)
        self.checker = StandInAgent("checker", delay)
        self.tools = Tools(
            store=self.store, events=self.events, source_for=lambda repo: self.source,
            classifier=self.classifier, checker=self.checker, writer=StandInWriter(),
        )  # fmt: skip
        self.workflow = build_workflow(self.db, Steps(self.tools))
        self.runner = Runner(self.workflow, self.tools)

    def add_case(self, **changes) -> str:
        case = sample_case(uuid.uuid4().hex[:12]).model_copy(update=changes)
        self.store.create_case(case, mode="test", is_sample=True)
        return case.id

    def status(self, case_id: str) -> str:
        return self.store.get(case_id).status

    async def until(self, case_id: str, *statuses: str, seconds: float = 20) -> str:
        end = time.monotonic() + seconds
        while (status := self.status(case_id)) not in statuses:
            assert time.monotonic() < end, f"still {status}: {self.store.get(case_id).error}"
            await asyncio.sleep(0.01)
        return status

    async def until_events(self, case_id: str, kind: str, count: int) -> None:
        async for _ in self.events.stream(case_id, 0):
            if self.types(case_id).count(kind) >= count:
                return

    def types(self, case_id: str) -> list[str]:
        return [event["type"] for event in self.store.events_after(case_id, 0, 1000)]
