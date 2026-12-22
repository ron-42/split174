"""The whole workflow on the sample case, with stand-in agents and a real git repo."""

from decimal import Decimal
from decimal import Decimal as D

import pytest
from agno.run.base import RunStatus
from agno.workflow import OnError

from app.core.review import answer_problem
from app.github import GitHubDown
from app.workflow import STEP_NAMES
from tests.harness import SAMPLE_ANSWERS, Backend


@pytest.fixture
def backend(tmp_path):
    return Backend(tmp_path)


async def reviewed(backend) -> str:
    case_id = backend.add_case()
    assert backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    return case_id


async def test_the_sample_case_matches_the_worked_example(backend):
    case_id = await reviewed(backend)
    questions = {q.id: q for q in backend.store.get(case_id).questions}
    assert set(questions) == set(SAMPLE_ANSWERS)
    assert all(answer_problem(questions[q], a) is None for q, a in SAMPLE_ANSWERS.items())

    assert backend.runner.finish(case_id, SAMPLE_ANSWERS)
    await backend.until(case_id, "done")
    result = backend.store.get(case_id).result
    assert result["totals"] == {
        "new_software": "5120.00",
        "maintenance": "2240.00",
        "other": "640.00",
        "needs_review": "0.00",
        "us_work": "0.00",
    }
    assert result["tax"] == {
        "deduction_split": "3050.67",
        "deduction_all_new": "266.67",
        "difference": "2784.00",
        "tax_effect": "584.64",
    }
    assert result["rules_used"] == ["R1", "R3", "R5", "R8"]  # not R7, the contractor settled it
    assert "The contractor settled 2 questions that our checks couldn't." in result["assumptions"]
    parts = [part for line in result["lines"] for part in line["parts"]]
    assert sum(D(part["amount"]) for part in parts) == D("8000.00")
    assert all(part["entry_id"] and part["item_ids"] for part in parts)
    assert result["summary"]["text"].endswith("Confirm with a US CPA.")


async def test_the_release_check_really_ran(backend):
    case_id = await reviewed(backend)
    items = backend.store.get(case_id).work["items"]
    states = {i: item["release"]["state"] for i, item in items.items() if item["release"]}
    assert states["PR-42"] == "released"
    assert states["PR-44"] == "not_released"  # a bug in gift cards, fixed before 1.5.0
    assert items["PR-42"]["release"]["proof"][0]["released_in"] == ["v1.4.0"]


async def test_the_checker_only_sees_costly_buckets(backend):
    await reviewed(backend)
    assert len(backend.classifier.calls) == 11  # 8 pull requests and 3 entries without one
    assert sorted(backend.checker.calls) == ["PR-42", "PR-45", "PR-46", "PR-48", "T12", "T7"]


async def test_unanswered_money_is_treated_as_new_software(backend):
    case_id = await reviewed(backend)
    backend.runner.finish(case_id, {})
    await backend.until(case_id, "done")
    result = backend.store.get(case_id).result
    assert result["totals"]["needs_review"] == "1920.00"  # 24 hours
    assert any("still needs review" in point for point in result["open_points"])


async def test_us_work_is_left_out_and_flagged(backend):
    from app.sample import sample_case

    entries = sample_case("x").entries
    entries[0] = entries[0].model_copy(update={"worked_in_us": True})
    case_id = backend.add_case(entries=entries)
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    backend.runner.finish(case_id, SAMPLE_ANSWERS)
    await backend.until(case_id, "done")
    result = backend.store.get(case_id).result
    assert result["totals"]["us_work"] == "800.00"
    assert any("Different rules apply" in point for point in result["open_points"])


async def test_hours_that_fit_no_line_are_always_named(backend):
    from app.sample import sample_case

    case = sample_case("x")
    entries = [e.model_copy(update={"line_id": "L1"}) for e in case.entries]
    entries[0] = entries[0].model_copy(update={"worked_in_us": True, "line_id": "L9"})
    second = case.invoice.lines[0].model_copy(update={"id": "L2"})
    invoice = case.invoice.model_copy(
        update={"lines": [*case.invoice.lines, second], "total": case.invoice.total * 2}
    )
    case_id = backend.add_case(entries=entries, invoice=invoice)
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    backend.runner.finish(case_id, {})
    await backend.until(case_id, "done")
    points = backend.store.get(case_id).result["open_points"]
    assert (
        "10 logged hours aren't tied to any amount on the invoice. "
        "10 of them were worked in the US, where different rules apply."
    ) in points


async def test_events_tell_the_whole_story_in_order(backend):
    case_id = await reviewed(backend)
    backend.runner.finish(case_id, SAMPLE_ANSWERS)
    await backend.until(case_id, "done")
    events = backend.store.events_after(case_id, 0, 1000)
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    types = [e["type"] for e in events]
    assert types[0] == "run.started" and types[-1] == "run.done"
    assert types.count("item.started") == types.count("item.done") == 11
    assert types.count("item.disagreed") == 1
    assert types.count("question.added") == 2
    assert [e["payload"]["step"] for e in events if e["type"] == "step.done"] == STEP_NAMES


async def test_the_audit_log_covers_every_step_and_call(backend):
    case_id = await reviewed(backend)
    rows = backend.store.rows("SELECT * FROM audit WHERE case_id = :id", id=case_id)
    assert {r["step"] for r in rows if not r["agent"]} == set(STEP_NAMES[:7])
    calls = [r for r in rows if r["agent"]]
    assert len(calls) == 17
    assert all(r["input_hash"] and r["output"] and r["input_tokens"] for r in calls)


class Broken:
    """A repo source that fails like GitHub does."""

    def clone_url(self, repo):
        return "/nowhere"

    async def pull_requests(self, *args):
        raise GitHubDown("GitHub did not answer properly (503).")


async def test_github_down_fails_the_case_with_a_plain_reason(tmp_path):
    backend = Backend(tmp_path, source=Broken())
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "failed")
    error = backend.store.get(case_id).error
    assert (error["cause"], error["step"]) == ("github", "ingest_github")
    assert "retry" in error["next"].lower()
    assert "run.done" not in backend.types(case_id)


@pytest.mark.parametrize("name", STEP_NAMES)
async def test_an_error_in_any_step_fails_the_case(backend, monkeypatch, name):
    from app.runner import Runner
    from app.steps import Steps
    from app.workflow import build_workflow

    async def broken(self, si, run_context):
        raise RuntimeError("boom")

    monkeypatch.setattr(Steps, name, broken)
    workflow = build_workflow(backend.db, Steps(backend.tools))
    backend.runner = Runner(workflow, backend.tools)
    case_id = backend.add_case()
    backend.runner.start(case_id)
    if await backend.until(case_id, "needs_review", "failed") == "needs_review":
        backend.runner.finish(case_id, SAMPLE_ANSWERS)
        await backend.until(case_id, "failed")
    assert backend.store.get(case_id).error["step"] == name
    assert backend.types(case_id)[-1] == "run.failed"
    saved = workflow.get_session(session_id=case_id).runs[-1]
    assert saved.status != RunStatus.completed


def test_every_step_fails_loudly(backend):
    steps = backend.workflow.steps
    assert [step.name for step in steps] == STEP_NAMES
    assert all(step.human_review.on_error == OnError.fail for step in steps)
    assert [s.name for s in steps if s.human_review.requires_user_input] == ["contractor_review"]


async def test_a_credit_is_not_counted_as_missing_hours(backend):
    from app.sample import sample_case

    case = sample_case("x")
    dev = case.invoice.lines[0]
    credit = dev.model_copy(update={"id": "L2", "hours": Decimal(-2), "amount": dev.rate * -2})
    lines, total = [dev, credit], dev.amount + credit.amount
    invoice = case.invoice.model_copy(update={"lines": lines, "total": total})
    case_id = backend.add_case(invoice=invoice)
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    backend.runner.finish(case_id, {})
    await backend.until(case_id, "done")
    points = backend.store.get(case_id).result["open_points"]
    assert not any("The time log has" in point for point in points)
