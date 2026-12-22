"""Splitting a line into parts that always add up, to the cent."""

import random
from decimal import Decimal as D

import pytest

from app.core.allocate import Share, allocate_line, bucket_totals, split_cents
from app.models import InvoiceLine


def line(amount: str, hours: str | None) -> InvoiceLine:
    return InvoiceLine(
        id="L1",
        description="Development",
        hours=D(hours) if hours else None,
        rate=None,
        amount=D(amount),
        source_text="",
    )


def share(item: str, hours: str, bucket: str = "new_software") -> Share:
    return Share(entry_id=f"T-{item}", item_ids=(item,), hours=D(hours), bucket=bucket)


def test_three_equal_parts_of_100_dollars():
    assert split_cents(D("100.00"), [D(1)] * 3) == [D("33.34"), D("33.33"), D("33.33")]


def test_the_largest_remainder_gets_the_spare_cent():
    # Exact shares are 0.14, 0.29 and 0.57 of a cent, so the last one gets it.
    assert split_cents(D("0.01"), [D(1), D(2), D(4)]) == [D("0.00"), D("0.00"), D("0.01")]


def test_a_credit_line_splits_too():
    assert split_cents(D("-100.00"), [D(1)] * 3) == [D("-33.34"), D("-33.33"), D("-33.33")]


@pytest.mark.parametrize("weights", [[], [D(0), D(0)], [D(1), D(-1)]])
def test_unusable_weights_are_refused(weights):
    with pytest.raises(ValueError):
        split_cents(D("10.00"), weights)


def test_an_amount_with_part_cents_is_refused():
    with pytest.raises(ValueError):
        split_cents(D("10.005"), [D(1)])


def test_splits_always_equal_the_total():
    rng = random.Random(174)
    for _ in range(2000):
        total = D(rng.randint(-10_000_000, 10_000_000)) / 100
        weights = [D(rng.randint(1, 4000)) / 100 for _ in range(rng.randint(1, 25))]
        parts = split_cents(total, weights)
        assert sum(parts) == total
        exact = [total * w / sum(weights) for w in weights]
        assert all(abs(p - e) < D("0.01") for p, e in zip(parts, exact, strict=True))


def test_the_worked_example_split():
    parts = allocate_line(
        line("8000.00", "100"),
        [share("PR-1", "64"), share("PR-2", "28", "maintenance"), share("T-3", "8", "other")],
    )
    assert bucket_totals(parts) == {
        "new_software": D("5120.00"),
        "maintenance": D("2240.00"),
        "other": D("640.00"),
        "needs_review": D("0.00"),
        "us_work": D("0.00"),
    }


def test_billed_hours_nobody_logged_go_to_needs_review():
    parts = allocate_line(line("1000.00", "10"), [share("PR-1", "6")])
    assert [(p.item_ids, p.bucket, p.hours, p.amount) for p in parts] == [
        (["PR-1"], "new_software", D("6"), D("600.00")),
        ([], "needs_review", D("4"), D("400.00")),
    ]


def test_more_logged_than_billed_still_adds_up():
    parts = allocate_line(line("1000.00", "10"), [share("A", "10"), share("B", "10")])
    assert [p.amount for p in parts] == [D("500.00"), D("500.00")]


@pytest.mark.parametrize("shares", [[], [share("PR-1", "5")]])
def test_a_line_without_hours_is_never_estimated(shares):
    parts = allocate_line(line("500.00", None), shares)
    assert [(p.item_ids, p.bucket, p.hours, p.amount) for p in parts] == [
        ([], "needs_review", None, D("500.00"))
    ]
