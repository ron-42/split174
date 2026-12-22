import pytest

from app.core.quotes import find_problem, quote_is_real
from app.models import Evidence
from tests.factories import item, verdict


def ev(source: str, quote: str) -> Evidence:
    return Evidence(source=source, quote=quote)


@pytest.mark.parametrize(
    "source, quote",
    [
        ("title", "Fix cart total being off by one"),
        ("body", "The total was   one too\nhigh."),  # only the spacing differs
        ("diff", "return sum(items) + 1"),
        ("diff", "-    return sum(items) + 1\n+    return sum(items)"),
        ("diff", "return sum(items) + 1\nreturn sum(items)"),  # copied without the +/- marks
        ("issue", "It adds 1 to every order."),
    ],
)
def test_real_quotes(source, quote):
    assert quote_is_real(ev(source, quote), item())


@pytest.mark.parametrize(
    "source, quote",
    [
        ("body", "The total was two too high."),
        ("body", "the total was one too high."),  # word for word includes capitals
        ("title", "The total was one too high."),  # right words, wrong place
        ("body", "the"),  # too short to prove anything
        ("body", ""),
        ("time_entry", "Fix cart total being off by one"),
    ],
)
def test_quotes_that_do_not_count(source, quote):
    assert not quote_is_real(ev(source, quote), item())


def test_a_short_source_can_be_quoted_whole():
    assert quote_is_real(ev("title", "Fix bug"), item(title="Fix bug"))


def test_a_good_verdict_has_no_problem():
    assert find_problem(verdict(), item()) is None


@pytest.mark.parametrize(
    "changes, says",
    [
        ({"evidence": [ev("body", "This was never written anywhere")]}, "quote"),
        ({"evidence": []}, "evidence"),
        ({"item_id": "PR-8"}, "item"),
        ({"rule_id": "R1"}, "rule"),
        ({"rule_id": "R42"}, "rule"),
    ],
)
def test_bad_verdicts_are_rejected(changes, says):
    assert says in find_problem(verdict(**changes), item())


def test_one_made_up_quote_spoils_the_verdict():
    good, bad = ev("title", "Fix cart total being off by one"), ev("body", "Invented words here")
    assert "quote" in find_problem(verdict(evidence=[good, bad]), item())
