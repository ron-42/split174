"""Live events. Saved first, then announced, so a dropped connection loses nothing."""

import asyncio
import json
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Literal

from app import metrics
from app.db import Store

HEARTBEAT_SECONDS = 15

EventType = Literal[
    "run.started", "step.started", "step.done", "item.started", "item.done", "item.disagreed",
    "question.added", "run.paused", "run.done", "run.failed", "run.cancelled",
]  # fmt: skip


class Events:
    def __init__(self, store: Store):
        self._store = store
        self._listeners: dict[str, set[asyncio.Event]] = defaultdict(set)

    def emit(self, case_id: str, kind: EventType, **payload) -> None:
        self._store.add_event(case_id, kind, payload)
        for bell in self._listeners.get(case_id, ()):
            bell.set()

    async def stream(self, case_id: str, after: int) -> AsyncIterator[str]:
        """Server-Sent Events from one point on. Each listener reads the table at its own
        pace, so a slow browser never holds up the run."""
        bell = asyncio.Event()
        self._listeners[case_id].add(bell)
        metrics.SSE_CLIENTS.inc()
        try:
            yield "retry: 1000\n\n"
            while True:
                bell.clear()  # before reading, so an event saved meanwhile rings again
                while batch := self._store.events_after(case_id, after):
                    for row in batch:
                        after = row["seq"]
                        yield f"id: {after}\ndata: {json.dumps(row)}\n\n"
                try:
                    async with asyncio.timeout(HEARTBEAT_SECONDS):
                        await bell.wait()
                except TimeoutError:
                    yield ": still here\n\n"
        finally:
            metrics.SSE_CLIENTS.dec()
            self._listeners[case_id].discard(bell)
            if not self._listeners[case_id]:
                del self._listeners[case_id]
