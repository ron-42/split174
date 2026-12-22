"""Concurrency, restarts, cancelling and live events. The stand-in agents sleep."""

import asyncio
import json

import pytest

from app.agents.base import AgentFailed
from app.events import Events
from app.models import Answer
from tests.harness import SAMPLE_ANSWERS, Backend


@pytest.fixture
def backend(tmp_path):
    return Backend(tmp_path, delay=0.03)


async def test_two_starts_at_once_give_one_run(backend):
    case_id = backend.add_case()
    results = await asyncio.gather(
        *(asyncio.to_thread(backend.store.move, case_id, "queued") for _ in range(8))
    )
    assert sorted(results) == [False] * 7 + [True]
    assert backend.runner.start(case_id) is False


class Counting:
    """Wraps an agent and remembers how many calls were open at once."""

    open = peak = 0
    per_case: dict = {}

    def __init__(self, agent):
        self._agent = agent
        self.name, self.model, self.version = agent.name, agent.model, agent.version

    async def check(self, item):
        Counting.open += 1
        Counting.peak = max(Counting.peak, Counting.open)
        try:
            return await self._agent.check(item)
        finally:
            Counting.open -= 1


async def test_ten_cases_stay_within_the_limits_and_all_finish(backend, monkeypatch):
    Counting.open = Counting.peak = 0
    backend.tools.classifier = Counting(backend.classifier)
    backend.tools.checker = Counting(backend.checker)
    # Without the cache, or the first case would answer for all the others.
    monkeypatch.setattr(backend.store, "cached_verdict", lambda key: None)
    cases = [backend.add_case() for _ in range(10)]
    for case_id in cases:
        assert backend.runner.start(case_id)
    assert [backend.runner.place_in_line(c) for c in cases] == [None, None, *range(1, 9)]
    peak_cases = 0
    while any(backend.status(c) != "needs_review" for c in cases):
        peak_cases = max(peak_cases, sum(backend.status(c) == "running" for c in cases))
        await asyncio.sleep(0.01)
    assert peak_cases == 2
    assert 5 < Counting.peak <= 8


async def test_one_case_never_uses_more_than_five_calls(backend):
    Counting.open = Counting.peak = 0
    backend.tools.classifier = Counting(backend.classifier)
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    assert Counting.peak == 5


async def test_a_killed_server_leaves_a_case_that_can_be_retried(tmp_path):
    first = Backend(tmp_path, delay=0.1)
    case_id = first.add_case()
    first.runner.start(case_id)
    await first.until_events(case_id, "item.done", 3)
    # Kill it: the tasks vanish and nothing gets to tidy up.
    for task in first.runner._tasks.values():
        task.cancel()
    await asyncio.sleep(0.05)
    assert first.status(case_id) == "running"
    finished = {row["key"] for row in first.store.rows("SELECT key FROM verdicts")}

    second = Backend(tmp_path)
    second.runner.recover()
    assert second.status(case_id) == "interrupted"
    assert second.runner.start(case_id)
    await second.until(case_id, "needs_review")
    assert len(second.classifier.calls) == 11 - len(finished)
    assert len(finished) >= 3


async def test_a_paused_case_survives_a_restart(tmp_path):
    first = Backend(tmp_path)
    case_id = first.add_case()
    first.runner.start(case_id)
    await first.until(case_id, "needs_review")
    second = Backend(tmp_path)
    second.runner.recover()
    assert second.status(case_id) == "needs_review"
    second.runner.finish(case_id, SAMPLE_ANSWERS)
    await second.until(case_id, "done")
    assert second.store.get(case_id).result["totals"]["maintenance"] == "2240.00"


async def test_cancel_leaves_no_tasks_and_keeps_finished_verdicts(backend):
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until_events(case_id, "item.done", 1)
    assert await backend.runner.cancel(case_id)
    await asyncio.sleep(0)
    assert backend.status(case_id) == "cancelled"
    others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    # Agno saves the cancelled run in one short task of its own. Nothing of ours is left.
    assert all("_persist_cancelled_run" in str(t.get_coro()) for t in others)
    if others:
        _, still_running = await asyncio.wait(others, timeout=2)
        assert not still_running
    assert backend.store.rows("SELECT key FROM verdicts")
    before = backend.types(case_id)
    await asyncio.sleep(0.1)
    assert backend.types(case_id) == before
    assert before[-1] == "run.cancelled"
    assert await backend.runner.cancel(case_id) is False


async def test_cancelling_a_waiting_case_frees_its_place(backend):
    cases = [backend.add_case() for _ in range(4)]
    for case_id in cases:
        backend.runner.start(case_id)
    await backend.runner.cancel(cases[2])
    assert backend.runner.place_in_line(cases[3]) == 1
    await backend.until(cases[3], "needs_review")


async def test_a_clean_stop_marks_running_cases(backend):
    cases = [backend.add_case() for _ in range(3)]
    for case_id in cases:
        backend.runner.start(case_id)
    await asyncio.sleep(0.05)
    await backend.runner.stop()
    assert [backend.status(c) for c in cases] == ["interrupted"] * 3


class FailsOn:
    def __init__(self, agent, *ids):
        self._agent, self._ids = agent, ids
        self.name, self.model, self.version = agent.name, agent.model, agent.version

    async def check(self, item):
        if item.id in self._ids:
            raise AgentFailed("timeout", "too slow")
        return await self._agent.check(item)


async def test_one_failing_item_becomes_a_question(backend):
    backend.tools.classifier = FailsOn(backend.classifier, "PR-41")
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    row = backend.store.get(case_id)
    assert "bucket:PR-41" in [q.id for q in row.questions]
    assert "couldn't be checked" in row.work["decisions"]["PR-41"]["reason"]


async def test_too_many_failing_items_stop_the_run(backend):
    backend.tools.classifier = FailsOn(backend.classifier, "PR-41", "PR-42", "PR-43")
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "failed")
    error = backend.store.get(case_id).error
    assert (error["cause"], error["step"]) == ("timeout", "classify")
    assert "3 of 11" in error["text"]


async def read(events: Events, case_id: str, after: int, count: int) -> list[int]:
    seen, stream = [], events.stream(case_id, after)
    async for chunk in stream:
        if chunk.startswith("id: "):
            seen.append(json.loads(chunk.split("data: ")[1])["seq"])
        if len(seen) == count:
            break
    await stream.aclose()
    return seen


async def test_a_dropped_stream_picks_up_where_it_left_off(backend):
    case_id = backend.add_case()
    reader = asyncio.create_task(read(backend.events, case_id, 0, 9))
    await asyncio.sleep(0)
    backend.runner.start(case_id)
    first = await reader  # drops while the run is still going
    await backend.until(case_id, "needs_review")
    total = len(backend.types(case_id))
    second = await read(backend.events, case_id, first[-1], total - len(first))
    assert first + second == list(range(1, total + 1))


async def test_a_quiet_stream_sends_a_heartbeat(backend, monkeypatch):
    monkeypatch.setattr("app.events.HEARTBEAT_SECONDS", 0.02)
    stream = backend.events.stream("nothing-yet", 0)
    assert (await anext(stream)).startswith("retry")
    assert (await anext(stream)).startswith(":")
    await stream.aclose()
    assert not backend.events._listeners


async def test_a_reader_that_never_reads_does_not_slow_the_run(backend):
    case_id = backend.add_case()
    stuck = backend.events.stream(case_id, 0)
    await anext(stuck)
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review", seconds=5)
    await stuck.aclose()


async def test_a_retry_keeps_only_answers_that_still_fit(backend):
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    good, stale = Answer(choice="maintenance"), Answer(choice="other")
    answers = {"bucket:PR-46": good, "bucket:PR-41": stale}
    saved = {name: answer.model_dump(mode="json") for name, answer in answers.items()}
    backend.store.save(case_id, answers=saved, result={"totals": {}})
    for state in ("finalizing", "failed"):
        backend.store.move(case_id, state)
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    row = backend.store.get(case_id)
    assert row.answers == {"bucket:PR-46": good}
    assert row.result is None
