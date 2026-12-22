"""The tax rules as data. Agents must cite one of these ids.

Source: IRS Notice 2023-63, which is interim guidance.
Change RULES_VERSION whenever a rule changes, because cached verdicts depend on it.
"""

from dataclasses import dataclass

from app.models import VerdictBucket

RULES_VERSION = "1"
NOTICE_URL = "https://www.irs.gov/pub/irs-drop/n-23-63.pdf"


@dataclass(frozen=True)
class Rule:
    id: str
    text: str
    bucket: VerdictBucket
    source: str | None
    also: tuple[VerdictBucket, ...] = ()  # other buckets the same rule can lead to
    note: str = ""


_ALL = [
    Rule(
        "R1",
        "Planning, design, writing code, or testing before release.",
        "new_software",
        "5.03",
    ),
    Rule(
        "R2",
        "Fixing defects before the software is released.",
        "new_software",
        "5.03(5)",
    ),
    Rule(
        "R3",
        "Fixing defects after release, with no added functionality and no material gain "
        "in speed or efficiency.",
        "maintenance",
        "5.05",
    ),
    Rule(
        "R4",
        "Any change after release that adds functionality or materially improves speed "
        "or efficiency.",
        "new_software",
        "5.02(2)",
    ),
    Rule(
        "R5",
        "Training, customer support, marketing, distribution or installation.",
        "other",
        "5.05",
    ),
    Rule(
        "R6",
        "Data conversion. Building software to do the conversion is new software.",
        "other",
        "5.05(1)",
        also=("new_software",),
    ),
    Rule(
        "R7",
        "Work the notice doesn't name: pure refactors, dependency upgrades, CI, documentation.",
        "unclear",
        None,
        note="CPA to confirm",
    ),
    Rule(
        "R8",
        "A fix to a feature that has not been released yet, even if the product itself is live.",
        "new_software",
        "5.03(5)",
        note="Our cautious reading",
    ),
]

RULES: dict[str, Rule] = {rule.id: rule for rule in _ALL}


def rule_allows(rule_id: str, bucket: str) -> bool:
    """Can this rule lead to this bucket? Any rule may end as "unclear"."""
    rule = RULES.get(rule_id)
    if rule is None:
        return False
    return bucket == "unclear" or bucket == rule.bucket or bucket in rule.also
