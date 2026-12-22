"""Runs cases in the background: at most two at a time, the rest wait in line.

The queue lives in this process, which is why the app must run exactly one worker.
"""

import asyncio
import logging
import time
from collections import deque
from dataclasses import asdict, dataclass

from agno.run.base import RunStatus
from agno.workflow import Workflow

from app import metrics
from app.failures import Failure, explain
from app.models import Answer
from app.steps import Tools
from app.workflow import STEP_NAMES, resume, start

log = logging.getLogger("split174")

CASES_AT_ONCE = 2


@dataclass(frozen=True)
class Job:
    case_id: str
    answers: dict | None = None  # None starts the case, answers finish it


class Runner:
    def __init__(self, workflow: Workflow, tools: Tools, cases_at_once: int = CASES_AT_ONCE):
        self._workflow = workflow
        self._t = tools
        self._places = cases_at_once
        self._waiting: deque[Job] = deque()
        self._tasks: dict[str, asyncio.Task] = {}  # keeps a reference, or Python may drop them
        self._stopping = False

    # What the API calls

    def start(self, case_id: str) -> bool:
        """False if the case was already started. Also used for Retry."""
        if self._stopping or not self._t.store.move(case_id, "queued"):
            return False
        self._t.store.save(case_id, error=None, result=None)
        self._enqueue(Job(case_id))
        return True

    def finish(self, case_id: str, answers: dict[str, Answer]) -> bool:
        """The contractor approved. False if the case wasn't waiting for that."""
        if self._stopping or not self._t.store.move(case_id, "finalizing"):
            return False
        data = {key: answer.model_dump(mode="json") for key, answer in answers.items()}
        self._t.store.save(case_id, answers=data)
        self._enqueue(Job(case_id, data))
        return True

    async def cancel(self, case_id: str) -> bool:
        if not self._t.store.move(case_id, "cancelled"):
            return False
        self._waiting = deque(job for job in self._waiting if job.case_id != case_id)
        self._set_gauges()
        if task := self._tasks.get(case_id):
            task.cancel()
            await asyncio.wait([task])
        self._count("cancelled")
        self._t.events.emit(case_id, "run.cancelled")
        return True

    def place_in_line(self, case_id: str) -> int | None:
        ids = [job.case_id for job in self._waiting]
        return ids.index(case_id) + 1 if case_id in ids else None

    @property
    def health(self) -> dict[str, int]:
        return {"running": len(self._tasks), "waiting": len(self._waiting)}

    # Starting up and shutting down

    def recover(self) -> None:
        """Cases a dead server left behind can be retried."""
        for case_id in self._t.store.unfinished():
            self._interrupt(case_id)

    async def stop(self) -> None:
        self._stopping = True
        self._waiting.clear()
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=10)
        self.recover()

    def _interrupt(self, case_id: str) -> None:
        if self._t.store.move(case_id, "interrupted"):
            failure = Failure(
                "interrupted", "The server stopped while this was running.",
                "Retry, and you won't pay for them twice.",
            )  # fmt: skip
            self._t.store.save(case_id, error=asdict(failure) | {"step": self._last_step(case_id)})
            self._count("interrupted")
            self._t.events.emit(case_id, "run.failed", status="interrupted", **asdict(failure))

    # Running

    def _enqueue(self, job: Job) -> None:
        self._waiting.append(job)
        self._fill_places()

    def _fill_places(self) -> None:
        while self._waiting and len(self._tasks) < self._places and not self._stopping:
            job = self._waiting.popleft()
            task = asyncio.create_task(self._work(job), name=f"case-{job.case_id}")
            self._tasks[job.case_id] = task
            task.add_done_callback(lambda ended, case_id=job.case_id: self._free(case_id, ended))
        self._set_gauges()

    def _free(self, case_id: str, ended: asyncio.Task) -> None:
        if self._tasks.get(case_id) is ended:  # a quick retry may already have a new task here
            del self._tasks[case_id]
        self._fill_places()

    async def _work(self, job: Job) -> None:
        case_id, began = job.case_id, time.monotonic()
        try:
            if job.answers is None:
                await self._first_half(case_id)
            else:
                await self._second_half(case_id, job.answers)
        except asyncio.CancelledError:
            raise  # whoever cancelled it also records the new state
        except Exception as error:
            self._fail(case_id, error)
        finally:
            self._t.store.add_seconds(case_id, time.monotonic() - began)
            if job.answers is not None and self._t.store.get(case_id).status == "done":
                seconds = self._t.store.get(case_id).work_seconds
                metrics.RUN_SECONDS.labels(self._t.mode).observe(seconds)

    async def _first_half(self, case_id: str) -> None:
        if not self._t.store.move(case_id, "running"):
            return
        self._t.events.emit(case_id, "run.started", steps=STEP_NAMES, mode=self._t.mode)
        run = await start(self._workflow, case_id)
        if not run.is_paused:
            raise RuntimeError(f"expected a pause, got {run.status}")
        self._t.store.save(case_id, run_id=run.run_id)
        if self._t.store.move(case_id, "needs_review"):
            questions = len(self._t.store.get(case_id).questions)
            self._t.events.emit(case_id, "run.paused", questions=questions)

    async def _second_half(self, case_id: str, answers: dict) -> None:
        run_id = self._t.store.get(case_id).run_id
        run = await resume(self._workflow, case_id, run_id, answers)
        if run.status != RunStatus.completed:
            raise RuntimeError(f"expected a finished run, got {run.status}")
        if self._t.store.move(case_id, "done"):
            self._count("done")
            self._t.events.emit(case_id, "run.done")

    def _fail(self, case_id: str, error: Exception) -> None:
        failure = explain(error)
        log.error(
            "run failed",
            extra={"case_id": case_id, "cause": failure.cause, "error": type(error).__name__},
            exc_info=error if failure.cause == "bug" else None,
        )
        if self._t.store.move(case_id, "failed"):
            step = self._last_step(case_id)
            self._t.store.save(case_id, error=asdict(failure) | {"step": step})
            self._count("failed")
            metrics.FAILURES.labels(failure.cause, self._t.mode).inc()
            self._t.events.emit(
                case_id, "run.failed", status="failed", step=step, **asdict(failure)
            )

    def _last_step(self, case_id: str) -> str | None:
        found = self._t.store.rows(
            "SELECT payload ->> 'step' AS step FROM events WHERE case_id = :id"
            " AND type = 'step.started' ORDER BY seq DESC LIMIT 1",
            id=case_id,
        )
        return found[0]["step"] if found else None

    def _count(self, status: str) -> None:
        metrics.RUNS.labels(status, self._t.mode).inc()

    def _set_gauges(self) -> None:
        metrics.RUNS_ACTIVE.set(len(self._tasks))
        metrics.QUEUE_DEPTH.set(len(self._waiting))
