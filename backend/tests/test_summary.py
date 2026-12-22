import json

import pytest

from app.core.summary import invented_numbers, plain_summary

FACTS = {
    "period": "1 to 30 November 2026",
    "invoice_total": "$8,000.00",
    "years_new_software_is_spread_over": 15,
    "tax_rate_percent": "21",
    "totals": {
        "new_software": "$5,120.00", "maintenance": "$2,240.00", "other": "$640.00",
        "needs_review": "$0.00", "us_work": "$0.00",
    },
    "first_year_only": {
        "deduction_with_this_split": "$3,050.67",
        "deduction_if_it_were_all_new_software": "$266.67", "less_tax_this_year": "$584.64",
    },
    "notice": "Notice 2023-63",
}  # fmt: skip


@pytest.mark.parametrize(
    "draft",
    [
        "New software came to $5,120, spread over 15 years.",
        "The 15-year part is $5120.00. See Notice 2023-63.",
        "At 21% the effect is $584.64.",
    ],
)
def test_numbers_from_the_facts_pass(draft):
    assert invented_numbers(draft, json.dumps(FACTS)) == []


@pytest.mark.parametrize(
    "draft, extra",
    [
        ("Maintenance was 28% of the invoice.", ["28"]),
        ("New software came to $5,121.", ["5121"]),
        ("About three thousand dollars.", ["thousand"]),
        ("Nearly half was maintenance.", ["half"]),
    ],
)
def test_invented_numbers_are_caught(draft, extra):
    assert invented_numbers(draft, json.dumps(FACTS)) == extra


def test_the_plain_summary_passes_its_own_check():
    text = plain_summary(FACTS)
    assert invented_numbers(text, json.dumps(FACTS)) == []
    assert "Not tax advice" in text
    assert "inside the US" not in text


def test_versions_count_as_numbers_from_the_facts():
    assert invented_numbers("It shipped in v1.4.0.", '["v1.4.0"]') == []
    assert invented_numbers("It shipped in 1.4.0.", '["v1.4.0"]') == []
    assert invented_numbers("It shipped in v1.5.0.", '["v1.4.0"]') != []
