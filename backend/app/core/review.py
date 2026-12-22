"""Questions for the contractor, and what their answers do to the invoice."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.core.allocate import Share, allocate_line, dollars
from app.core.match import (
    assign_lines,
    hours_add_up,
    is_hourly,
    needs_split,
    resolve_entry,
    split_parts,
)
from app.core.parse import Problem
from app.core.reconcile import BUCKET_CHOICES, Decision
from app.models import (
    Allocation,
    Answer,
    Choice,
    Invoice,
    InvoiceLine,
    Question,
    SplitPart,
    TimeEntry,
)

LEAVE = Choice(id="needs_review", label="Not sure, leave it for the CPA")
_SIDE = {"new_software": "new work", "maintenance": "fixing released code"}


@dataclass(frozen=True)
class Work:
    """Everything known about an invoice before the contractor answers."""

    invoice: Invoice
    entries: Sequence[TimeEntry]
    items_of: Mapping[str, Sequence[str]]  # time entry id -> work item ids
    titles: Mapping[str, str]
    decisions: Mapping[str, Decision]
    problems: Sequence[Problem]

    @property
    def buckets(self) -> dict[str, str]:
        return {item: decision.bucket for item, decision in self.decisions.items()}

    @property
    def mixed(self) -> set[str]:
        return {item for item, decision in self.decisions.items() if decision.mixed}


def build_questions(work: Work) -> list[Question]:
    foreign = [entry for entry in work.entries if not entry.worked_in_us]
    return [
        *_ask_about_problems(work.problems),
        *(_ask_about_line(line) for line in work.invoice.lines if not is_hourly(line)),
        *_ask_which_line(work),
        *(decision.question for decision in work.decisions.values() if decision.question),
        *(_ask_for_hours(work, entry) for entry in foreign if _split_needed(work, entry)),
    ]


def _ask_about_problems(problems: Sequence[Problem]) -> list[Question]:
    """One question per line. Two with the same id would share one answer."""
    texts: dict[str | None, list[str]] = {}
    for problem in problems:
        texts.setdefault(problem.line_id, []).append(problem.text)
    return [_ask_about_amounts(line_id, " ".join(found)) for line_id, found in texts.items()]


def _ask_about_amounts(line_id: str | None, text: str) -> Question:
    where = line_id or "total"
    what = "this line" if line_id else "the whole invoice"
    return Question(
        id=f"invoice:{where}",
        kind="invoice",
        item_id=where,
        text=text,
        choices=[
            Choice(id="continue", label="The amounts are right, carry on"),
            Choice(id="needs_review", label=f"Leave {what} for the CPA"),
        ],
    )


def _ask_about_line(line: InvoiceLine) -> Question:
    return Question(
        id=f"line:{line.id}",
        kind="line_bucket",
        item_id=line.id,
        text=f"“{line.description}” ({dollars(line.amount)}) has no hours. What was it for?",
        choices=BUCKET_CHOICES,
    )


def _ask_which_line(work: Work) -> list[Question]:
    hourly = [line for line in work.invoice.lines if is_hourly(line)]
    if not hourly:
        return []
    homeless = [e for e in work.entries if not assign_lines([e], work.invoice.lines)[e.id]]
    # Every line is offered. Leaving one out would make the right answer impossible.
    choices = [
        Choice(id=line.id, label=f"{line.description} ({dollars(line.amount)}, {line.hours} hours)")
        for line in hourly
    ]
    return [
        Question(
            id=f"entry:{entry.id}",
            kind="entry_line",
            item_id=entry.id,
            text=f"Which invoice line covers “{entry.description}” ({entry.hours} hours)?",
            choices=[*choices, LEAVE],
        )
        for entry in homeless
    ]


def _split_needed(work: Work, entry: TimeEntry) -> bool:
    return needs_split(work.items_of[entry.id], work.buckets, work.mixed)


def _ask_for_hours(work: Work, entry: TimeEntry) -> Question:
    parts = [
        SplitPart(id=part, label=work.titles[item] + (f": {_SIDE[side]}" if side else ""))
        for part, item, side in split_parts(work.items_of[entry.id], work.mixed)
    ]
    return Question(
        id=f"hours:{entry.id}",
        kind="hours_split",
        item_id=entry.id,
        text=f"How did the {entry.hours} hours on “{entry.description}” split?",
        choices=[
            Choice(id="hours", label="Enter the hours for each part"),
            Choice(id="new_software", label="Treat all of it as new software"),
            LEAVE,
        ],
        hours=entry.hours,
        parts=parts,
    )


def answer_problem(question: Question, answer: Answer | None) -> str | None:
    """Why an answer can't be accepted, or None if it can."""
    if answer is None:
        return "This question has no answer yet."
    if answer.choice not in {choice.id for choice in question.choices}:
        return "That isn't one of the choices."
    if question.kind == "hours_split" and answer.choice == "hours":
        parts = [part.id for part in question.parts]
        if not hours_add_up(question.hours, parts, answer.hours):
            return f"The parts must add up to {question.hours} hours."
    return None


def allocate_invoice(work: Work, answers: Mapping[str, Answer]) -> list[Allocation]:
    """Every dollar on the invoice, split. Unanswered questions become needs_review."""

    def choice(question_id: str) -> str | None:
        return answers[question_id].choice if question_id in answers else None

    buckets = work.buckets
    for item in buckets:
        picked = choice(f"bucket:{item}")
        if picked and picked != "needs_review":
            buckets[item] = picked

    line_of = assign_lines(work.entries, work.invoice.lines)
    shares: dict[str, list[Share]] = {line.id: [] for line in work.invoice.lines}
    for entry in work.entries:
        home = line_of[entry.id] or choice(f"entry:{entry.id}")
        if home in shares:
            answer = answers.get(f"hours:{entry.id}")
            items = work.items_of[entry.id]
            shares[home] += resolve_entry(entry, items, buckets, answer, work.mixed)

    doubtful = {p.line_id for p in work.problems
                if choice(f"invoice:{p.line_id or 'total'}") != "continue"}  # fmt: skip
    parts = []
    for line in work.invoice.lines:
        if doubtful & {line.id, None}:
            parts += allocate_line(line.model_copy(update={"hours": None}), [])
        elif not is_hourly(line):
            part = allocate_line(line, [])[0]
            picked = choice(f"line:{line.id}")
            parts.append(part.model_copy(update={"bucket": picked}) if picked else part)
        else:
            parts += allocate_line(line, shares[line.id])
    return parts
