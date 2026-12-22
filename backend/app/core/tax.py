"""First-year deduction, with the split and without it. Full calendar tax year only."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

FOREIGN_YEARS = 15
FIRST_YEAR = Decimal("0.5")  # the first year counts from its midpoint


@dataclass(frozen=True)
class TaxResult:
    deduction_split: Decimal
    deduction_all_new: Decimal
    difference: Decimal
    tax_effect: Decimal


def spread_first_year(amount: Decimal) -> Decimal:
    return amount * FIRST_YEAR / FOREIGN_YEARS


def compare(totals: Mapping[str, Decimal], tax_rate: Decimal) -> TaxResult:
    """The split invoice against treating the whole invoice as new software."""
    if not 0 <= tax_rate <= 1:
        raise ValueError("the tax rate must be between 0 and 1")
    # When in doubt, use the 15-year bucket. US work is left out of both sides.
    spread = totals["new_software"] + totals["needs_review"]
    now = totals["maintenance"] + totals["other"]
    split = spread_first_year(spread) + now
    all_new = spread_first_year(spread + now)
    difference = split - all_new
    return TaxResult(split, all_new, difference, difference * tax_rate)


def to_cents(amount: Decimal) -> Decimal:
    """For display only. Never feed the result back into a calculation."""
    return amount.quantize(Decimal("0.01"), ROUND_HALF_UP)
