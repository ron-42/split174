"""Put the finished split together: lines, totals, tax, assumptions and open points."""

from collections.abc import Mapping, Sequence
from datetime import date

from app.core.allocate import bucket_totals, dollars
from app.core.match import is_hourly
from app.core.review import Work
from app.core.tax import FOREIGN_YEARS, TaxResult, to_cents
from app.models import Allocation, Answer, Case

NOTICE = "IRS Notice 2023-63"
_USE = {
    "own_use": "The client uses the software in its own business, so it counts as released "
    "when the client puts it into service.",
    "sold_or_licensed": "The client sells or licenses the software, so it counts as released "
    "when it is ready for sale or licensing.",
}
_RELEASES = {
    "tags": "Releases were read from the repo's version tags.",
    "deploy_on_merge": "Each merged change was treated as released on the day it was merged.",
    "manual_dates": "Release dates were entered by the contractor.",
}


def day(when: date) -> str:
    return f"{when:%b} {when.day}, {when.year}"


def split_lines(case: Case, parts: Sequence[Allocation]) -> list[dict]:
    lines = []
    for line in case.invoice.lines:
        mine = [part for part in parts if part.line_id == line.id]
        lines.append(
            line.model_dump(mode="json")
            | {
                "parts": [
                    part.model_dump(mode="json") | {"id": f"{line.id}.{n}"}
                    for n, part in enumerate(mine, start=1)
                ]
            }
        )
    return lines


def assumptions(
    case: Case, rules_used: Sequence[str], has_statements: bool, settled: int
) -> list[str]:
    found = [
        f"The work was done outside the US, in {case.work_country}, except where marked.",
        "The client pays the invoice in the same full calendar tax year.",
        _USE[case.software_use]
        + (" The contractor wasn't sure about this." if case.software_use_is_assumption else ""),
        _RELEASES[case.release_mode],
    ]
    if "R8" in rules_used:
        found.append(
            "Fixes to features that weren't released yet count as new software. "
            "This is our cautious reading."
        )
    if settled:
        questions = "1 question" if settled == 1 else f"{settled} questions"
        found.append(f"The contractor settled {questions} that our checks couldn't.")
    if has_statements:
        found.append("Work without a pull request rests on the contractor's statement only.")
    return found


def open_points(
    case: Case, work: Work, parts: Sequence[Allocation], notes: Sequence[str]
) -> list[str]:
    points = list(notes)
    totals = bucket_totals(parts)
    if totals["needs_review"]:
        points.append(
            f"{dollars(totals['needs_review'])} still needs review. "
            "It is treated as new software until a CPA decides."
        )
    if totals["us_work"]:
        points.append(
            f"{dollars(totals['us_work'])} was for work inside the US. "
            "Different rules apply, so it is left out of the calculation."
        )
    logged = sum(entry.hours for entry in work.entries)
    billed = sum(line.hours for line in work.invoice.lines if is_hourly(line))  # not credits
    if billed and logged != billed:
        points.append(f"The time log has {logged} hours and the invoice bills {billed}.")
    points += _unplaced(work, parts)
    outside = [e for e in work.entries if not case.date_from <= e.date <= case.date_to]
    if outside:
        entries = "1 time entry is" if len(outside) == 1 else f"{len(outside)} time entries are"
        points.append(f"{entries} dated outside {day(case.date_from)} to {day(case.date_to)}.")
    points += [
        f'"{work.titles[item]}": {decision.reason} CPA to confirm.'
        for item, decision in work.decisions.items()
        if decision.rule_id == "R7" and not decision.mixed
    ]
    return points


def _unplaced(work: Work, parts: Sequence[Allocation]) -> list[str]:
    """Hours that no invoice amount rests on. Easy to miss, so they are always named."""
    used = {part.entry_id for part in parts}
    left = [entry for entry in work.entries if entry.id not in used]
    if not left:
        return []
    text = f"{sum(e.hours for e in left)} logged hours aren't tied to any amount on the invoice."
    if in_us := sum(entry.hours for entry in left if entry.worked_in_us):
        text += f" {in_us} of them were worked in the US, where different rules apply."
    return [text]


def tax_view(tax: TaxResult) -> dict[str, str]:
    names = ("deduction_split", "deduction_all_new", "difference", "tax_effect")
    return {name: str(to_cents(getattr(tax, name))) for name in names}


def summary_facts(case: Case, result: dict, answers: Mapping[str, Answer]) -> dict:
    """What the summary writer may know. Money is written the way it should appear."""

    def money(amount: str) -> str:
        return dollars(to_cents(type(case.tax_rate)(amount)))

    tax = result["tax"]

    return {
        "client": case.invoice.client,
        "period": f"{day(case.date_from)} to {day(case.date_to)}",
        "invoice_total": money(str(case.invoice.total)),
        "lines": [
            {"description": line["description"], "amount": money(line["amount"])}
            for line in result["lines"]
        ],
        "totals": {bucket: money(amount) for bucket, amount in result["totals"].items()},
        # Long names on purpose: with short ones, the writer said this year's effect took 15 years.
        "first_year_only": {
            "deduction_with_this_split": money(tax["deduction_split"]),
            "deduction_if_it_were_all_new_software": money(tax["deduction_all_new"]),
            "extra_deduction_this_year": money(tax["difference"]),
            "less_tax_this_year": money(tax["tax_effect"]),
        },
        "tax_rate_percent": f"{case.tax_rate * 100:.2f}".rstrip("0").rstrip("."),
        "years_new_software_is_spread_over": FOREIGN_YEARS,
        "rules_used": result["rules_used"],
        "questions_answered_by_contractor": len(answers),
        "assumptions": result["assumptions"],
        "open_points": result["open_points"],
        "source": NOTICE,
    }
