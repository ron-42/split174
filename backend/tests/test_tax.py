from decimal import Decimal as D

import pytest

from app.core.tax import compare, to_cents


def totals(**amounts: str) -> dict[str, D]:
    names = ("new_software", "maintenance", "other", "needs_review", "us_work")
    return {name: D(amounts.get(name, "0")) for name in names}


def test_the_worked_example():
    result = compare(
        totals(new_software="5120", maintenance="2240", other="640"), tax_rate=D("0.21")
    )
    assert to_cents(result.deduction_split) == D("3050.67")
    assert to_cents(result.deduction_all_new) == D("266.67")
    assert to_cents(result.difference) == D("2784.00")
    assert to_cents(result.tax_effect) == D("584.64")


def test_nothing_is_rounded_before_display():
    result = compare(totals(new_software="5120", maintenance="2880"), tax_rate=D("0.21"))
    assert result.deduction_split != to_cents(result.deduction_split)


def test_needs_review_is_treated_as_new_software():
    unsure = compare(totals(needs_review="3000"), tax_rate=D("0.21"))
    new = compare(totals(new_software="3000"), tax_rate=D("0.21"))
    assert unsure == new
    assert unsure.difference == 0


def test_us_work_is_left_out_of_both_sides():
    with_us = compare(totals(maintenance="100", us_work="900"), tax_rate=D("0.21"))
    without = compare(totals(maintenance="100"), tax_rate=D("0.21"))
    assert with_us == without


@pytest.mark.parametrize("rate", ["-0.01", "1.01"])
def test_an_impossible_tax_rate_is_refused(rate):
    with pytest.raises(ValueError):
        compare(totals(other="1"), tax_rate=D(rate))
