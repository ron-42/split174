from datetime import date
from decimal import Decimal as D

import pytest

from app.core.allocate import bucket_totals
from app.core.parse import Problem
from app.core.reconcile import Decision, reconcile
from app.core.review import Work, allocate_invoice, answer_problem, build_questions
from app.models import Answer, Invoice, InvoiceLine, TimeEntry
from tests.factories import item, verdict


def line(id="L1", hours="10", amount="800.00") -> InvoiceLine:
    return InvoiceLine(
        id=id, description=f"Dev {id}", hours=D(hours) if hours else None, rate=None,
        amount=D(amount), source_text="",
    )  # fmt: skip


def entry(id: str, hours: str, **more) -> TimeEntry:
    return TimeEntry(id=id, date=date(2026, 1, 5), hours=D(hours), description=f"Work {id}", **more)


def decided(id: str, bucket: str, **more) -> Decision:
    return Decision(id, bucket, "R1", "agent", "", **more)


def work(lines, entries, items_of, decisions, problems=()) -> Work:
    total = sum(x.amount for x in lines)
    return Work(
        invoice=Invoice(lines=lines, total=total),
        entries=entries,
        items_of=items_of,
        titles={d.item_id: f"Title {d.item_id}" for d in decisions},
        decisions={d.item_id: d for d in decisions},
        problems=list(problems),
    )


def totals(parts) -> dict[str, D]:
    return {bucket: amount for bucket, amount in bucket_totals(parts).items() if amount}


def test_nothing_unclear_means_no_questions():
    w = work([line()], [entry("T1", "10")], {"T1": ["PR-1"]}, [decided("PR-1", "new_software")])
    assert build_questions(w) == []
    assert totals(allocate_invoice(w, {})) == {"new_software": D("800.00")}


def test_an_answer_moves_the_money_and_no_answer_leaves_it_for_review():
    unsure = reconcile(item(id="PR-1"), verdict(), verdict("new_software"))
    w = work([line()], [entry("T1", "10")], {"T1": ["PR-1"]}, [unsure])
    assert [q.id for q in build_questions(w)] == ["bucket:PR-1"]
    answered = {"bucket:PR-1": Answer(choice="maintenance")}
    assert totals(allocate_invoice(w, answered)) == {"maintenance": D("800.00")}
    left = {"bucket:PR-1": Answer(choice="needs_review")}
    assert totals(allocate_invoice(w, left)) == {"needs_review": D("800.00")}
    assert totals(allocate_invoice(w, {})) == {"needs_review": D("800.00")}


def test_a_mixed_pull_request_asks_for_hours_that_must_add_up():
    w = work(
        [line()], [entry("T1", "10")], {"T1": ["PR-1"]}, [decided("PR-1", "unclear", mixed=True)]
    )
    [question] = build_questions(w)
    assert (question.kind, question.hours) == ("hours_split", D("10"))
    assert [p.id for p in question.parts] == ["PR-1/new_software", "PR-1/maintenance"]
    good = Answer(choice="hours", hours={"PR-1/new_software": "7.5", "PR-1/maintenance": "2.5"})
    bad = Answer(choice="hours", hours={"PR-1/new_software": "7.5", "PR-1/maintenance": "2"})
    assert answer_problem(question, good) is None
    assert "add up to 10 hours" in answer_problem(question, bad)
    assert totals(allocate_invoice(w, {question.id: good})) == {
        "new_software": D("600.00"),
        "maintenance": D("200.00"),
    }


def test_a_line_without_hours_is_asked_about_never_estimated():
    w = work([line(hours=None)], [], {}, [])
    [question] = build_questions(w)
    assert (question.id, question.kind) == ("line:L1", "line_bucket")
    assert totals(allocate_invoice(w, {})) == {"needs_review": D("800.00")}
    answered = allocate_invoice(w, {"line:L1": Answer(choice="other")})
    assert totals(answered) == {"other": D("800.00")}
    assert answered[0].hours is None


def test_an_entry_that_fits_two_lines_is_asked_about():
    w = work(
        [line("L1"), line("L2")],
        [entry("T1", "10"), entry("T2", "10", line_id="L2")],
        {"T1": ["PR-1"], "T2": ["PR-1"]},
        [decided("PR-1", "new_software")],
    )
    [question] = build_questions(w)
    assert question.id == "entry:T1"
    assert [c.id for c in question.choices] == ["L1", "L2", "needs_review"]
    assert totals(allocate_invoice(w, {"entry:T1": Answer(choice="L1")})) == {
        "new_software": D("1600.00")
    }
    assert totals(allocate_invoice(w, {}))["needs_review"] == D("800.00")


def test_an_arithmetic_mistake_blocks_only_its_own_line():
    w = work(
        [line("L1"), line("L2")],
        [entry("T1", "10", line_id="L1"), entry("T2", "10", line_id="L2")],
        {"T1": ["PR-1"], "T2": ["PR-1"]},
        [decided("PR-1", "new_software")],
        [Problem("L1", "10 hours x $90 is $900, not $800.")],
    )
    [question] = build_questions(w)
    assert question.text.startswith("10 hours")
    assert totals(allocate_invoice(w, {})) == {
        "needs_review": D("800.00"),
        "new_software": D("800.00"),
    }
    carried_on = allocate_invoice(w, {"invoice:L1": Answer(choice="continue")})
    assert totals(carried_on) == {"new_software": D("1600.00")}


def test_us_time_is_left_out_and_asks_nothing():
    w = work(
        [line()],
        [entry("T1", "4", worked_in_us=True), entry("T2", "6")],
        {"T1": ["PR-1", "PR-2"], "T2": ["PR-1"]},
        [decided("PR-1", "new_software"), decided("PR-2", "maintenance")],
    )
    assert build_questions(w) == []
    assert totals(allocate_invoice(w, {})) == {
        "us_work": D("320.00"),
        "new_software": D("480.00"),
    }


@pytest.mark.parametrize("answer", [None, Answer(choice="banana")])
def test_answers_are_checked(answer):
    unsure = reconcile(item(id="PR-1"), None, None)
    assert answer_problem(unsure.question, answer)


def test_two_problems_on_one_line_make_one_question():
    problems = [Problem("L1", "Not in the PDF."), Problem("L1", "The sums are off.")]
    [question] = build_questions(work([line()], [], {}, [], problems))
    assert question.text == "Not in the PDF. The sums are off."


def test_every_hourly_line_can_be_chosen():
    lines = [line(id=f"L{n}") for n in range(1, 6)]
    decisions = [decided("PR-1", "maintenance")]
    [question] = build_questions(work(lines, [entry("T1", "2")], {"T1": ["PR-1"]}, decisions))
    assert [choice.id for choice in question.choices] == [x.id for x in lines] + ["needs_review"]


def test_a_credit_does_not_make_us_ask_about_every_time_entry():
    lines = [line(), line(id="L2", hours="-2", amount="-160.00")]
    decisions = [decided("PR-1", "maintenance")]
    made = work(lines, [entry("T1", "10")], {"T1": ["PR-1"]}, decisions)
    assert [question.id for question in build_questions(made)] == ["line:L2"]
