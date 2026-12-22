"""Split invoice lines into parts that add up exactly, to the cent."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import get_args

from app.models import Allocation, InvoiceLine, MoneyBucket

CENT = Decimal("0.01")


def dollars(value: Decimal) -> str:
    return f"-${-value:,}" if value < 0 else f"${value:,}"


@dataclass(frozen=True)
class Share:
    """Hours from one time entry that belong in one bucket."""

    entry_id: str
    item_ids: tuple[str, ...]
    hours: Decimal
    bucket: MoneyBucket


def split_cents(total: Decimal, weights: Sequence[Decimal]) -> list[Decimal]:
    """Largest-remainder method: round every part down, then hand out the spare cents
    to the parts that lost the most. Ties go to the earlier part."""
    if total != total.quantize(CENT):
        raise ValueError("the total has part cents")
    whole = sum(weights, Decimal(0))
    if whole <= 0 or any(weight < 0 for weight in weights):
        raise ValueError("weights must be zero or more, with a sum above zero")
    if total < 0:
        return [-part for part in split_cents(-total, weights)]

    cents = total / CENT
    exact = [cents * weight / whole for weight in weights]
    parts = [share.to_integral_value(ROUND_DOWN) for share in exact]
    spare = int(cents - sum(parts))
    lost_most = sorted(range(len(parts)), key=lambda i: parts[i] - exact[i])
    for i in lost_most[:spare]:
        parts[i] += 1
    return [part * CENT for part in parts]


def allocate_line(line: InvoiceLine, shares: Sequence[Share]) -> list[Allocation]:
    """Split one line in proportion to hours. Anything unexplained goes to needs_review."""

    def part(entry_id, item_ids, bucket, hours, amount) -> Allocation:
        return Allocation(
            line_id=line.id,
            entry_id=entry_id,
            item_ids=list(item_ids),
            bucket=bucket,
            hours=hours,
            amount=amount,
        )

    if not line.hours or not shares:
        return [part(None, [], "needs_review", line.hours, line.amount)]

    rows = [(s.entry_id, s.item_ids, s.bucket, s.hours) for s in shares]
    unexplained = line.hours - sum(share.hours for share in shares)
    if unexplained > 0:
        rows.append((None, (), "needs_review", unexplained))
    amounts = split_cents(line.amount, [row[3] for row in rows])
    return [part(*row, amount) for row, amount in zip(rows, amounts, strict=True)]


def bucket_totals(parts: Iterable[Allocation]) -> dict[str, Decimal]:
    totals = {bucket: Decimal("0.00") for bucket in get_args(MoneyBucket)}
    for part in parts:
        totals[part.bucket] += part.amount
    return totals
