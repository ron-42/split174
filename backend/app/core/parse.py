"""Read CSV invoices and time logs, and check the arithmetic on any invoice."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.allocate import CENT, dollars
from app.models import Invoice, InvoiceLine, TimeEntry

MAX_ROWS = 2000
# 8000, 8,000.00 and 1,00,000.00. Not 8000,00: dropping that comma would make it 100 times bigger.
_NUMBER = re.compile(r"-?(?=[\d.])(\d{1,12}|\d{1,3}(,\d{2,3}){0,4},\d{3})?(\.\d{1,6})?")

_TOTAL = re.compile(r"(sub|grand )?-?\s?total( due| amount)?:?|amount due:?|balance due:?", re.I)


class BadFile(Exception):
    """The message is written for the person who uploaded the file."""


@dataclass(frozen=True)
class Problem:
    line_id: str | None  # None means the total
    text: str


def to_number(text: str) -> Decimal | None:
    """None if it isn't clearly a number. A guess here would change someone's invoice."""
    text = re.sub(r"\s|\$|USD", "", text)
    return Decimal(text.replace(",", "")) if _NUMBER.fullmatch(text) and text[-1] != "." else None


def _rows(text: str, needed: set[str]) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff").strip()))
    if not reader.fieldnames:
        raise BadFile("The file is empty.")
    if len(reader.fieldnames) == 1 and re.search(r"[;\t]", reader.fieldnames[0]):
        raise BadFile("Put commas between the columns, not semicolons or tabs.")
    reader.fieldnames = [re.sub(r"[\s_]+", " ", n or "").strip().lower() for n in reader.fieldnames]
    if len(set(reader.fieldnames)) < len(reader.fieldnames):
        raise BadFile("Two columns have the same name.")
    if missing := needed - set(reader.fieldnames):
        raise BadFile(f"Missing column: {', '.join(sorted(missing))}.")
    try:
        found = list(enumerate(reader, start=2))
    except csv.Error:
        raise BadFile("We couldn't read this as a CSV. Check the quotes and long cells.") from None
    # An unquoted 1,200.00 makes two cells. Dropping the second would turn it into 1 dollar.
    if spilled := [number for number, row in found if any(row.get(None, []))]:
        raise BadFile(
            f"Row {spilled[0]} has more cells than the header. "
            'Put quotes around anything with a comma, like "8,000.00".'
        )
    rows = [
        (number, {key: (value or "").strip() for key, value in row.items() if isinstance(key, str)
                  and not isinstance(value, list)})
        for number, row in found
    ]  # fmt: skip
    rows = [(number, row) for number, row in rows if any(row.values())]
    if not rows:
        raise BadFile("The file has a header but no rows.")
    if blank := [number for number, row in rows if not row.get("description")]:
        raise BadFile(f"Row {blank[0]} has no description. Say what it was for.")
    if len(rows) > MAX_ROWS:
        raise BadFile(f"The file has more than {MAX_ROWS} rows.")
    return rows


def _number(text: str, name: str, row: int) -> Decimal | None:
    if not text:
        return None
    value = to_number(text)
    if value is None:
        shown = text if len(text) <= 40 else f"{text[:40]}…"
        raise BadFile(f"In row {row}, {name} is not a number: {shown!r}. Write it like 8,000.00.")
    return value


def parse_invoice_csv(text: str) -> Invoice:
    lines = []
    for row, cells in _rows(text, {"description", "amount"}):
        if _TOTAL.fullmatch(cells["description"]):
            raise BadFile(f"Row {row} is a total, not work. Take it out. We add up the lines.")
        amount = _number(cells["amount"], "amount", row)
        if amount is None or amount != amount.quantize(Decimal("0.01")):
            raise BadFile(f"In row {row}, the amount must be in dollars and cents.")
        lines.append(
            InvoiceLine(
                id=f"L{len(lines) + 1}",
                description=cells["description"],
                hours=_number(cells.get("hours", ""), "hours", row),
                rate=_number(cells.get("rate", ""), "rate", row),
                amount=amount,
                source_text=", ".join(value for value in cells.values() if value),
            )
        )
    return Invoice(lines=lines, total=sum((line.amount for line in lines), Decimal(0)))


def parse_timelog_csv(text: str) -> list[TimeEntry]:
    entries = []
    for row, cells in _rows(text, {"date", "hours", "description"}):
        try:
            if len(cells["date"]) != 10:
                raise ValueError
            day = date.fromisoformat(cells["date"])
        except ValueError:
            raise BadFile(f"In row {row}, write the date as YYYY-MM-DD.") from None
        hours = _number(cells["hours"], "hours", row)
        if hours is None or hours <= 0:
            raise BadFile(f"In row {row}, hours must be more than zero.")
        where = cells.get("worked in us", "").lower()
        if where not in {"", "no", "n", "false", "0", "yes", "y", "true", "1"}:
            raise BadFile(f"In row {row}, 'worked in us' must be yes or no.")
        line = cells.get("line", "").upper().removeprefix("L")
        entries.append(
            TimeEntry(
                id=f"T{len(entries) + 1}",
                date=day,
                hours=hours,
                description=cells["description"],
                refs=[r for r in re.split(r"[;,\s]+", cells.get("refs", "")) if r],
                worked_in_us=where in {"yes", "y", "true", "1"},
                line_id=f"L{line}" if line else None,
            )
        )
    return entries


def check_invoice(invoice: Invoice) -> list[Problem]:
    """hours x rate must equal the amount, and the lines must add up to the total."""
    problems = []
    for line in invoice.lines:
        if line.hours is None or line.rate is None:
            continue
        expected = line.hours * line.rate
        if abs(expected - line.amount) >= Decimal("0.01"):
            right = dollars(expected.quantize(CENT))
            text = f"{line.hours} hours x {dollars(line.rate)} is {right}, "
            text += f"not {dollars(line.amount)}."
            problems.append(Problem(line.id, text))
    added = sum((line.amount for line in invoice.lines), Decimal(0))
    if added != invoice.total:
        text = f"The lines add up to {dollars(added)}, "
        text += f"but the invoice total is {dollars(invoice.total)}."
        problems.append(Problem(None, text))
    return problems
