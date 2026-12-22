"""The fixed "invoice-split" workflow: eleven steps, always in the same order."""

import json

from agno.db.sqlite import SqliteDb
from agno.run.workflow import WorkflowRunOutput
from agno.workflow import OnError, Step, StepInput, StepOutput, Workflow
from agno.workflow.types import HumanReview, UserInputField

from app.steps import StepFunction, Steps

STEP_NAMES = [
    "read_invoice", "ingest_github", "release_check", "match_work", "classify", "blind_check",
    "reconcile", "contractor_review", "allocate", "tax_calc", "write_summary",
]  # fmt: skip


def step(name: str, fn: StepFunction, retries: int = 1, **review) -> Step:
    """Agno skips failed steps by default. This makes every failure stop the run."""
    return Step(
        name=name,
        executor=fn,
        max_retries=retries,  # 1 means two attempts, so steps must be safe to run twice
        human_review=HumanReview(on_error=OnError.fail, **review),
    )


def build_workflow(db: SqliteDb, steps: Steps) -> Workflow:
    def tracked(name: str) -> StepFunction:
        fn, tools = getattr(steps, name), steps.t

        async def run(si: StepInput, run_context) -> StepOutput:
            case_id = run_context.session_id
            tools.events.emit(case_id, "step.started", step=name)
            try:
                out = await fn(si, run_context)
            except Exception as error:
                tools.store.audit(case_id, mode=tools.mode, step=name, outcome=type(error).__name__)
                raise
            tools.store.audit(case_id, mode=tools.mode, step=name, outcome="ok", output=out.content)
            more = run_context.session_state.pop("announce", {})
            tools.events.emit(case_id, "step.done", step=name, note=out.content, **more)
            return out

        run.__name__ = name  # Agno lists step functions by name
        return run

    # Agents already retry each item, so running these two steps again would pay twice.
    once = {"classify": 0, "blind_check": 0}
    # Keep the pause at the top level: inside a Condition it runs without pausing.
    pause = dict(
        requires_user_input=True,
        user_input_message="Answer open questions and approve the split",
        user_input_schema=[UserInputField(name="review_json", field_type="str", required=True)],
    )
    return Workflow(
        id="invoice-split",
        name="invoice-split",
        db=db,
        telemetry=False,
        steps=[
            step(
                name,
                tracked(name),
                retries=once.get(name, 1),
                **(pause if name == "contractor_review" else {}),
            )
            for name in STEP_NAMES
        ],
    )


async def start(workflow: Workflow, case_id: str) -> WorkflowRunOutput:
    return await workflow.arun(case_id, session_id=case_id)


async def resume(workflow: Workflow, case_id: str, run_id: str, answers: dict) -> WorkflowRunOutput:
    """Works after a restart too, because the paused run is read from the database."""
    session = workflow.get_session(session_id=case_id)
    paused = next(run for run in session.runs if run.run_id == run_id)
    paused.steps_requiring_user_input[0].set_user_input(review_json=json.dumps(answers))
    return await workflow.acontinue_run(paused, session_id=case_id)
