"""Matching hours to work. Hours only ever come from the time log or the invoice."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from app.core.allocate import Share
from app.core.match import assign_lines, doubts, match_entry, needs_split, resolve_entry
from app.models import Answer, InvoiceLine, LinkedIssue, PullRequest, TimeEntry


def entry(description="", hours="5", refs=(), **more) -> TimeEntry:
    return TimeEntry(
        id="T1", date=date(2026, 1, 5), hours=D(hours), description=description,
        refs=list(refs), **more,
    )  # fmt: skip


def line(id: str, hours: str | None = "10") -> InvoiceLine:
    return InvoiceLine(
        id=id, description="Dev", hours=D(hours) if hours else None, rate=None,
        amount=D("800"), source_text="",
    )  # fmt: skip


PULLS = [
    PullRequest(number=12, title="Add export", issues=[LinkedIssue(number=40, title="Export")]),
    PullRequest(number=13, title="ABC-77 Fix login"),
]


def test_pull_requests_are_found_in_refs_and_text():
    assert match_entry(entry(refs=["#12"]), PULLS, "acme/shop").pr_numbers == [12]
    assert match_entry(entry("Worked on PR 13 and #12"), PULLS, "acme/shop").pr_numbers == [13, 12]
    link = "https://github.com/acme/shop/pull/12"
    assert match_entry(entry(link), PULLS, "acme/shop").pr_numbers == [12]


def test_an_issue_or_ticket_leads_to_its_pull_request():
    assert match_entry(entry(refs=["#40"]), PULLS, "acme/shop").pr_numbers == [12]
    assert match_entry(entry(refs=["ABC-77"]), PULLS, "acme/shop").pr_numbers == [13]


def test_a_reference_nobody_can_find_is_reported():
    result = match_entry(entry(refs=["#99", "XYZ-1"]), PULLS, "acme/shop")
    assert result.pr_numbers == []
    assert result.missing == ["#99", "XYZ-1"]


def test_ordinary_words_and_numbers_are_not_references():
    result = match_entry(entry("Call about UTF-8, 3 meetings, v2"), PULLS, "acme/shop")
    assert (result.pr_numbers, result.missing) == ([], [])


NEW, FIX = "new_software", "maintenance"


def test_one_pull_request_takes_all_the_hours():
    shares = resolve_entry(entry(), ["PR-12"], {"PR-12": FIX})
    assert shares == [Share("T1", ("PR-12",), D("5"), FIX)]


def test_several_in_one_bucket_stay_together():
    shares = resolve_entry(entry(), ["PR-12", "PR-13"], {"PR-12": NEW, "PR-13": NEW})
    assert shares == [Share("T1", ("PR-12", "PR-13"), D("5"), NEW)]


BOTH = {"PR-12": NEW, "PR-13": FIX}


def test_several_in_different_buckets_need_the_contractor():
    assert needs_split(["PR-12", "PR-13"], BOTH, ())
    shares = resolve_entry(entry(), ["PR-12", "PR-13"], BOTH)
    assert shares == [Share("T1", ("PR-12", "PR-13"), D("5"), "needs_review")]


def test_the_contractors_split_is_used():
    answer = Answer(choice="hours", hours={"PR-12": "3.5", "PR-13": "1.5"})
    assert resolve_entry(entry(), ["PR-12", "PR-13"], BOTH, answer) == [
        Share("T1", ("PR-12",), D("3.5"), NEW),
        Share("T1", ("PR-13",), D("1.5"), FIX),
    ]


@pytest.mark.parametrize(
    "hours", [{"PR-12": "9", "PR-13": "1"}, {"PR-12": "5"}, {"PR-12": "6", "PR-13": "-1"}]
)
def test_a_split_that_does_not_add_up_is_never_used(hours):
    answer = Answer(choice="hours", hours=hours)
    assert resolve_entry(entry(), ["PR-12", "PR-13"], BOTH, answer)[0].bucket == "needs_review"


def test_a_mixed_pull_request_is_split_by_kind_of_work():
    answer = Answer(choice="hours", hours={"PR-12/new_software": "4", "PR-12/maintenance": "1"})
    shares = resolve_entry(entry(), ["PR-12"], {"PR-12": "unclear"}, answer, mixed={"PR-12"})
    assert [(s.hours, s.bucket) for s in shares] == [(D("4"), NEW), (D("1"), FIX)]


def test_the_contractor_can_call_it_all_new_software():
    answer = Answer(choice="new_software")
    shares = resolve_entry(entry(), ["PR-12", "PR-13"], BOTH, answer)
    assert shares == [Share("T1", ("PR-12", "PR-13"), D("5"), NEW)]


def test_unclear_becomes_needs_review():
    assert resolve_entry(entry(), ["PR-12"], {"PR-12": "unclear"})[0].bucket == "needs_review"


def test_us_time_is_kept_apart_whatever_the_work_was():
    shares = resolve_entry(entry(worked_in_us=True), ["PR-12"], {"PR-12": NEW})
    assert shares == [Share("T1", ("PR-12",), D("5"), "us_work")]


def test_one_line_takes_every_entry():
    assert assign_lines([entry()], [line("L1")]) == {"T1": "L1"}


def test_only_lines_with_hours_are_candidates():
    assert assign_lines([entry()], [line("L1"), line("L2", hours=None)]) == {"T1": "L1"}


def test_with_several_lines_the_entry_must_say_which():
    lines = [line("L1"), line("L2")]
    assert assign_lines([entry()], lines) == {"T1": None}
    assert assign_lines([entry(line_id="L2")], lines) == {"T1": "L2"}
    assert assign_lines([entry(line_id="L9")], lines) == {"T1": None}


def test_work_by_someone_else_or_from_before_the_period_is_pointed_out():
    mine = PullRequest(
        number=7, title="Fix", author="Dev-One", merged_at=datetime(2026, 1, 5, tzinfo=UTC)
    )
    assert doubts(mine, "dev-one", date(2026, 1, 1)) == []
    assert doubts(mine, "dev-two", date(2026, 2, 1)) == [
        "#7 was opened by Dev-One, not by dev-two.",
        "#7 was merged on Jan 5, 2026, before the invoice period.",
    ]


@pytest.mark.parametrize("ref", ["https://github.com/other/repo/pull/12", "other/repo#12"])
def test_a_link_to_another_repo_is_never_proof_from_this_one(ref):
    result = match_entry(entry(ref), PULLS, "acme/shop")
    assert (result.pr_numbers, result.missing) == ([], ["other/repo#12"])


def test_links_to_this_repo_work_in_every_form():
    for ref in (
        "https://github.com/Acme/Shop/pull/12",
        "acme/shop#12",
        "github.com/acme/shop/issues/40",
    ):
        assert match_entry(entry(ref), PULLS, "acme/shop").pr_numbers == [12]
