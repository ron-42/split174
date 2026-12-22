"""The eleven steps of the workflow. Each may run twice, so each must be safe to repeat."""

import asyncio
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field

from agno.workflow import StepInput, StepOutput

from app import metrics
from app.agents.base import AgentFailed, ItemAgent, Reply
from app.agents.reader import InvoiceReader
from app.agents.writer import write_summary
from app.core.allocate import bucket_totals
from app.core.match import doubts, find_refs, match_entry
from app.core.parse import Problem, check_invoice
from app.core.reconcile import Decision, reconcile
from app.core.result import assumptions, open_points, split_lines, summary_facts, tax_view
from app.core.review import Work, allocate_invoice, answer_problem, build_questions
from app.core.tax import compare
from app.db import Store
from app.events import Events
from app.failures import TooManyFailures
from app.github import GitHubDown, RepoSource
from app.gitrepo import CloneTooLarge, GitError, check_release, cloned
from app.models import (
    Allocation,
    Answer,
    Case,
    PullRequest,
    Question,
    TimeEntry,
    Verdict,
    WorkItem,
)
from app.rules import RULES_VERSION

log = logging.getLogger("split174")

CALLS_PER_CASE = 5
CALLS_IN_APP = 8
MAX_FAILED_SHARE = 0.2
COSTLY = ("maintenance", "other")  # the buckets where a mistake understates the client's tax


@dataclass
class Tools:
    """Everything the steps need from outside. Tests swap in fakes."""

    store: Store
    events: Events
    source_for: Callable[[str], RepoSource]
    classifier: ItemAgent
    checker: ItemAgent
    writer: object
    reader: InvoiceReader | None = None
    mode: str = "test"
    app_limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(CALLS_IN_APP))


@dataclass(frozen=True)
class Checked:
    item: WorkItem
    verdict: Verdict | None
    failure: str = ""


def _done(text: str) -> StepOutput:
    return StepOutput(content=text)


def cache_key(agent: ItemAgent, item: WorkItem) -> str:
    parts = (agent.name, agent.model, agent.version, RULES_VERSION, item.model_dump_json())
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def decision_from(data: dict) -> Decision:
    question = data["question"]
    return Decision(**data | {"question": Question.model_validate(question) if question else None})


def decision_to(decision: Decision) -> dict:
    question = decision.question.model_dump(mode="json") if decision.question else None
    return asdict(decision) | {"question": question}


class Steps:
    def __init__(self, tools: Tools):
        self.t = tools

    # Helpers

    def _case(self, run_context) -> Case:
        return self.t.store.get(run_context.session_id).case

    def record(
        self, case_id: str, step: str, agent, reply: Reply | None, error: AgentFailed | None,
        input_hash: str = "",
    ) -> None:  # fmt: skip
        """One agent call: the audit log and the metrics always agree, because both start here."""
        t, usage = self.t, reply.usage if reply else error.usage
        outcome = error.kind if error else "ok"
        output = reply.content if reply else ""
        cost = Reply("", agent.model, usage).cost
        t.store.audit(
            case_id, mode=t.mode, step=step, outcome=outcome, agent=agent.name, model=agent.model,
            input_hash=input_hash, tokens=usage.tokens, seconds=usage.seconds, cost=cost,
            output=output if isinstance(output, str) else output.model_dump_json(),
        )  # fmt: skip
        metrics.AGENT_CALLS.labels(agent.name, agent.model, outcome, t.mode).inc()
        metrics.AGENT_SECONDS.labels(agent.name, t.mode).observe(usage.seconds)
        for kind, count in usage.tokens.items():
            metrics.TOKENS.labels(agent.name, agent.model, kind, t.mode).inc(count)
        metrics.COST.labels(agent.name, agent.model, t.mode).inc(float(cost or 0))
        if outcome == "bad_quote":
            metrics.QUOTES_REJECTED.labels(t.mode).inc()

    async def _check_all(
        self, case_id: str, step: str, agent: ItemAgent, items: list[WorkItem],
        on_start: Callable[[WorkItem], None], on_done: Callable[[Checked], None],
    ) -> list[Checked]:  # fmt: skip
        """Run one agent over many items. A failed item is reported, never dropped."""
        case_limit = asyncio.Semaphore(CALLS_PER_CASE)

        async def one(item: WorkItem) -> Checked:
            async with case_limit, self.t.app_limit:
                on_start(item)
                checked = await self._check_one(case_id, step, agent, item)
            on_done(checked)
            return checked

        async with asyncio.TaskGroup() as group:  # cancelling the step cancels every check
            tasks = [group.create_task(one(item)) for item in items]
        results = [task.result() for task in tasks]
        failed = Counter(checked.failure for checked in results if checked.failure)
        if failed.total() > MAX_FAILED_SHARE * len(results):
            raise TooManyFailures(failed.total(), len(results), failed.most_common(1)[0][0])
        return results

    async def _check_one(self, case_id: str, step: str, agent: ItemAgent, item) -> Checked:
        key = cache_key(agent, item)
        if cached := self.t.store.cached_verdict(key):
            return Checked(item, cached)
        try:
            reply = await agent.check(item)
        except AgentFailed as error:
            self.record(case_id, step, agent, None, error, key)
            log.warning("check failed", extra={"case_id": case_id, "kind": error.kind})
            return Checked(item, None, error.kind)
        self.t.store.cache_verdict(key, reply.content, agent.model)
        self.record(case_id, step, agent, reply, None, key)
        return Checked(item, reply.content)

    def _announce(self, case_id: str, decision: Decision) -> None:
        emit = self.t.events.emit
        if decision.disagreed:
            metrics.DISAGREEMENTS.labels(self.t.mode).inc()
            emit(case_id, "item.disagreed", item_id=decision.item_id)
        metrics.ITEMS.labels(decision.bucket, decision.decided_by, self.t.mode).inc()
        emit(
            case_id, "item.done", item_id=decision.item_id, bucket=decision.bucket,
            decided_by=decision.decided_by, reason=decision.reason,
            cost=str(self.t.store.case_cost(case_id)),
        )  # fmt: skip

    # The steps

    async def read_invoice(self, si: StepInput, run_context) -> StepOutput:
        case_id, state = run_context.session_id, run_context.session_state
        case, pdf = self._case(run_context), self.t.store.pdf(case_id)
        if pdf is None:
            problems = check_invoice(case.invoice)
        else:
            invoice, problems, reply = await self.t.reader.read(pdf)
            self.record(case_id, "read_invoice", self.t.reader, reply, None)
            # What the contractor typed wins over what the reader found.
            typed = {k: v for k in ("client", "number") if (v := getattr(case.invoice, k))}
            case = case.model_copy(update={"invoice": invoice.model_copy(update=typed)})
            self.t.store.save(case_id, data=case.model_dump_json())
        state["problems"] = [asdict(problem) for problem in problems]
        return _done(f"{len(case.invoice.lines)} lines")

    async def ingest_github(self, si: StepInput, run_context) -> StepOutput:
        case = self._case(run_context)
        refs = [find_refs(entry, case.repo) for entry in case.entries]
        numbers = {n for found in refs for n in found.numbers}
        has_tickets = any(found.tickets for found in refs)
        pulls = await self.t.source_for(case.repo).pull_requests(
            case.repo, case.github_username, case.date_from, case.date_to, numbers, has_tickets
        )
        matches = [match_entry(entry, pulls, case.repo) for entry in case.entries]
        used = {n for match in matches for n in match.pr_numbers}
        # Pull requests nobody logged hours for have no money attached, so we leave them alone.
        kept = [pull.model_dump(mode="json") for pull in pulls if pull.number in used]
        run_context.session_state["pulls"] = kept
        return _done(f"{len(kept)} pull requests")

    async def release_check(self, si: StepInput, run_context) -> StepOutput:
        case = self._case(run_context)
        pulls = [PullRequest.model_validate(p) for p in run_context.session_state["pulls"]]
        found: dict[str, dict] = {}
        if pulls:
            limit = asyncio.Semaphore(2)
            try:
                async with cloned(self.t.source_for(case.repo).clone_url(case.repo)) as clone:

                    async def one(pull: PullRequest):
                        async with limit:
                            mode, dates = case.release_mode, case.release_dates
                            return await check_release(clone, pull, mode, dates)

                    checks = await asyncio.gather(*map(one, pulls))
                found = {
                    str(pull.number): check.model_dump(mode="json")
                    for pull, check in zip(pulls, checks, strict=True)
                }
            except CloneTooLarge as error:
                log.warning("repo too large", extra={"case_id": case.id})
                found = {
                    str(p.number): {"state": "unknown", "reason": str(error), "proof": []}
                    for p in pulls
                }
            except GitError as error:
                raise GitHubDown("GitHub didn't let us copy the repo.") from error
        run_context.session_state["releases"] = found
        return _done(f"{len(found)} release checks")

    async def match_work(self, si: StepInput, run_context) -> StepOutput:
        case, state = self._case(run_context), run_context.session_state
        pulls = [PullRequest.model_validate(p) for p in state["pulls"]]
        items: dict[str, WorkItem] = {
            f"PR-{pull.number}": WorkItem(
                id=f"PR-{pull.number}", kind="pr", title=pull.title, body=pull.body, url=pull.url,
                labels=pull.labels, files=pull.files, issues=pull.issues, comments=pull.comments,
                release=state["releases"][str(pull.number)],
            )
            for pull in pulls
        }  # fmt: skip
        items_of = {}
        notes = [n for p in pulls for n in doubts(p, case.github_username, case.date_from)]
        for entry in case.entries:
            match = match_entry(entry, pulls, case.repo)
            items_of[entry.id] = [f"PR-{number}" for number in match.pr_numbers] or [entry.id]
            if not match.pr_numbers:
                items[entry.id] = WorkItem(id=entry.id, kind="time_entry", title=entry.description)
            if match.missing:
                missing = ", ".join(match.missing)
                notes.append(
                    f'"{entry.description}" mentions {missing}, '
                    "which we couldn't find in this repo."
                )
        foreign = {i for e in case.entries if not e.worked_in_us for i in items_of[e.id]}
        state["items"] = {i: x.model_dump(mode="json") for i, x in items.items()}
        state["to_check"] = [item_id for item_id in items if item_id in foreign]
        state["items_of"], state["notes"] = items_of, notes
        # The live view learns here which hours belong to which items.
        run_context.session_state["announce"] = {
            "entries": [_entry_view(entry, items_of) for entry in case.entries],
            "items": [{"id": i, "title": items[i].title, "kind": items[i].kind} for i in items],
        }
        return _done(f"{len(items)} work items")

    async def classify(self, si: StepInput, run_context) -> StepOutput:
        case_id, state = run_context.session_id, run_context.session_state
        items = [WorkItem.model_validate(state["items"][i]) for i in state["to_check"]]

        def on_start(item: WorkItem) -> None:
            self.t.events.emit(case_id, "item.started", item_id=item.id, title=item.title)

        def on_done(checked: Checked) -> None:
            if checked.verdict is None or checked.verdict.bucket not in COSTLY:
                self._announce(case_id, reconcile(checked.item, checked.verdict, None))

        results = await self._check_all(
            case_id, "classify", self.t.classifier, items, on_start, on_done
        )
        state["first"] = {
            r.item.id: r.verdict.model_dump(mode="json") if r.verdict else None for r in results
        }
        return _done(f"{len(results)} items classified")

    async def blind_check(self, si: StepInput, run_context) -> StepOutput:
        case_id, state = run_context.session_id, run_context.session_state
        first = _verdicts(state["first"])
        ids = [i for i, verdict in first.items() if verdict and verdict.bucket in COSTLY]
        items = [WorkItem.model_validate(state["items"][i]) for i in ids]

        def on_done(checked: Checked) -> None:
            self._announce(
                case_id, reconcile(checked.item, first[checked.item.id], checked.verdict)
            )

        results = await self._check_all(
            case_id, "blind_check", self.t.checker, items, lambda item: None, on_done
        )
        state["second"] = {
            r.item.id: r.verdict.model_dump(mode="json") if r.verdict else None for r in results
        }
        return _done(f"{len(results)} items checked twice")

    async def reconcile(self, si: StepInput, run_context) -> StepOutput:
        case_id, state = run_context.session_id, run_context.session_state
        first, second = _verdicts(state["first"]), _verdicts(state["second"])
        decisions = {
            i: reconcile(WorkItem.model_validate(state["items"][i]), first[i], second.get(i))
            for i in state["to_check"]
        }
        for i in state["items"]:
            if i not in decisions:
                reason = "Worked inside the US, so it wasn't checked."
                decisions[i] = Decision(i, "unclear", None, "nobody", reason)
        state["decisions"] = {i: decision_to(d) for i, d in decisions.items()}
        questions = build_questions(work_from(self._case(run_context), state))
        saved = ("items", "items_of", "decisions", "first", "second", "problems", "notes")
        self.t.store.save(
            case_id,
            work={name: state[name] for name in saved},
            questions=[question.model_dump(mode="json") for question in questions],
            answers=self._still_valid(case_id, questions),
        )
        for question in questions:
            self.t.events.emit(
                case_id, "question.added", question_id=question.id, text=question.text
            )
        return _done(f"{len(questions)} questions")

    def _still_valid(self, case_id: str, questions: list[Question]) -> dict:
        """After a retry, keep the answers that still fit a question and drop the rest."""
        given = self.t.store.get(case_id).answers
        return {
            q.id: given[q.id].model_dump(mode="json")
            for q in questions
            if q.id in given and not answer_problem(q, given[q.id])
        }

    async def contractor_review(self, si: StepInput, run_context) -> StepOutput:
        answers = json.loads(si.additional_data["user_input"]["review_json"])
        run_context.session_state["answers"] = answers
        return _done(f"{len(answers)} answers")

    async def allocate(self, si: StepInput, run_context) -> StepOutput:
        case, state = self._case(run_context), run_context.session_state
        parts = allocate_invoice(work_from(case, state), _answers(state))
        if sum(part.amount for part in parts) != sum(line.amount for line in case.invoice.lines):
            raise ArithmeticError("the parts don't add up to the invoice")
        state["parts"] = [part.model_dump(mode="json") for part in parts]
        return _done(f"{len(parts)} parts")

    async def tax_calc(self, si: StepInput, run_context) -> StepOutput:
        case, state = self._case(run_context), run_context.session_state
        parts = [Allocation.model_validate(part) for part in state["parts"]]
        work, totals = work_from(case, state), bucket_totals(parts)
        used = {i for part in parts for i in part.item_ids}
        answers = _answers(state)
        # Work the contractor settled rests on their answer, not on a rule we picked.
        ours = {
            i: decision
            for i, decision in work.decisions.items()
            if i in used and not decision.mixed and f"bucket:{i}" not in answers
        }
        rules = sorted({decision.rule_id for decision in ours.values() if decision.rule_id})
        settled = sum(answer.choice != "needs_review" for answer in answers.values())
        statements = any(state["items"][i]["kind"] == "time_entry" for i in used)
        state["result"] = {
            "lines": split_lines(case, parts),
            "totals": {bucket: str(amount) for bucket, amount in totals.items()},
            "tax": tax_view(compare(totals, case.tax_rate)),
            "tax_rate": str(case.tax_rate),
            "rules_used": rules,
            "assumptions": assumptions(case, rules, statements, settled),
            "open_points": open_points(case, work, parts, state["notes"]),
        }
        return _done("tax worked out")

    async def write_summary(self, si: StepInput, run_context) -> StepOutput:
        case_id, state = run_context.session_id, run_context.session_state
        facts = summary_facts(self._case(run_context), state["result"], _answers(state))

        def on_reply(reply, error) -> None:
            self.record(case_id, "write_summary", self.t.writer, reply, error)

        async with self.t.app_limit:
            summary = await write_summary(self.t.writer, facts, on_reply)
        result = state["result"] | {"summary": asdict(summary), "facts": facts}
        self.t.store.save(case_id, result=result)
        return _done("done")


def _entry_view(entry: TimeEntry, items_of: dict[str, list[str]]) -> dict:
    return {
        "id": entry.id,
        "hours": str(entry.hours),
        "item_ids": items_of[entry.id],
        "worked_in_us": entry.worked_in_us,
    }


def _verdicts(saved: dict[str, dict | None]) -> dict[str, Verdict | None]:
    return {i: Verdict.model_validate(v) if v else None for i, v in saved.items()}


def _answers(state: dict) -> dict[str, Answer]:
    return {key: Answer.model_validate(answer) for key, answer in state["answers"].items()}


def work_from(case: Case, state: dict) -> Work:
    return Work(
        invoice=case.invoice,
        entries=case.entries,
        items_of=state["items_of"],
        titles={i: item["title"] for i, item in state["items"].items()},
        decisions={i: decision_from(d) for i, d in state["decisions"].items()},
        problems=[Problem(**problem) for problem in state["problems"]],
    )


StepFunction = Callable[[StepInput, object], Awaitable[StepOutput]]
