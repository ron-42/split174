import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import InvoiceLine
from app.rules import RULES, rule_allows

CORE = Path(__file__).parent.parent / "app" / "core"


def test_the_eight_rules_are_there_with_their_buckets():
    assert {rule.id: rule.bucket for rule in RULES.values()} == {
        "R1": "new_software",
        "R2": "new_software",
        "R3": "maintenance",
        "R4": "new_software",
        "R5": "other",
        "R6": "other",
        "R7": "unclear",
        "R8": "new_software",
    }


def test_a_verdict_must_match_the_bucket_of_its_rule():
    assert rule_allows("R3", "maintenance")
    assert not rule_allows("R1", "maintenance")
    assert rule_allows("R6", "new_software")  # software built to do the conversion
    assert not rule_allows("R99", "new_software")


def test_any_rule_may_end_as_unclear():
    assert all(rule_allows(rule_id, "unclear") for rule_id in RULES)


def test_money_cannot_be_a_float():
    with pytest.raises(ValidationError):
        InvoiceLine(id="L1", description="x", hours=None, rate=None, amount=0.1, source_text="")


def test_core_imports_nothing_from_outside():
    allowed = {"app", "pydantic", "dataclasses", "decimal", "re", "typing", "collections", "enum"}
    allowed |= {"datetime", "math", "itertools", "unicodedata", "csv", "io", "hashlib"}
    for file in CORE.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] in allowed, f"{file.name} imports {name}"
                if name.startswith("app"):
                    assert name.startswith(("app.core", "app.models", "app.rules")), name
