"""Check the summary writer's numbers, and write a plain summary without it."""

import re
from decimal import Decimal

_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_WORDS = re.compile(r"\b(hundred|thousand|million|dozen|half|third|quarter|double|twice)\b", re.I)


def numbers_in(text: str) -> set[Decimal]:
    text = re.sub(r"(?<=\w)-(?=\d)|(?<=\d)-(?=\w)", " ", text)  # "PR-41", "15-year", "2023-63"
    text = re.sub(r"\bv(?=\d)", " ", text)  # "v1.4.0"
    return {Decimal(found.replace(",", "")) for found in _NUMBER.findall(text)}


def invented_numbers(draft: str, facts_json: str) -> list[str]:
    """Numbers in the draft that are not in the facts, including ones written as words."""
    extra = numbers_in(draft) - numbers_in(facts_json)
    return sorted(map(str, extra)) + sorted({word.lower() for word in _WORDS.findall(draft)})


def plain_summary(facts: dict) -> str:
    totals, first = facts["totals"], facts["first_year_only"]
    years = facts["years_new_software_is_spread_over"]
    parts = [
        f"This invoice from {facts['period']} totals {facts['invoice_total']}.",
        f"New software: {totals['new_software']}, spread over {years} years. "
        f"Maintenance: {totals['maintenance']}. Other work: {totals['other']}. "
        f"Still needs review: {totals['needs_review']}.",
    ]
    if Decimal(re.sub(r"[$,]", "", totals["us_work"])):
        parts.append(
            f"{totals['us_work']} was for work done inside the US. "
            "Different rules apply, so it is left out of the calculation."
        )
    parts += [
        f"First-year deduction with this split: {first['deduction_with_this_split']}. "
        "Treating the whole invoice as new software: "
        f"{first['deduction_if_it_were_all_new_software']}.",
        f"At a {facts['tax_rate_percent']}% tax rate, the difference changes this year's tax "
        f"by {first['less_tax_this_year']}. This is mostly timing, and it only helps this year if "
        "the client has taxable income.",
        "Not tax advice. Confirm with a US CPA.",
    ]
    return "\n\n".join(parts)
