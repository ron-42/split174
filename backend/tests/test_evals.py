"""The scoring is checked by hand here, with made-up answers. These are not results."""

import json

import pytest

from evals import run
from evals.collect import PER_REPO, TUNING
from evals.data import CANDIDATES, GOLDEN, read_lines
from evals.score import Outcome, compare_packs, same_across_runs, score, title_baseline
from tests.factories import item


def outcome(id, label, first, final, **more):
    return Outcome(id=id, label=label, first=first, second=None, final=final,
                   asked=final == "unclear", **more)  # fmt: skip


def test_dangerous_errors_only_go_one_way():
    result = score([
        ("new_software", "maintenance"),  # dangerous
        ("new_software", "other"),  # dangerous
        ("new_software", "unclear"),  # a question, not a mistake
        ("maintenance", "new_software"),  # wrong, but costs nothing later
        ("maintenance", "maintenance"),
    ])  # fmt: skip
    assert (result["dangerous"], result["could_be_dangerous"]) == (2, 3)
    assert (result["right"], result["decided"], result["total"]) == (1, 4, 5)
    assert result["per_bucket"]["maintenance"] == {"right": 1, "total": 2}


def test_the_title_baseline():
    assert title_baseline("Fixes the login") == "maintenance"
    assert title_baseline("Add export") == "new_software"


def test_same_answer_across_runs():
    runs = [
        outcome("a", "other", None, final, run=n)
        for n, final in enumerate(["other", "other", "unclear"])
    ] + [outcome("b", "other", None, "other", run=n) for n in range(3)]
    assert same_across_runs(runs) == {"same": 1, "total": 2}


def test_a_smaller_pack_that_makes_more_dangerous_errors_does_not_ship():
    full = [outcome("a", "new_software", "new_software", "x", first_input=1000)]
    small = [outcome("a", "new_software", "maintenance", "x", first_input=250)]
    result = compare_packs(full, small)
    assert result["total_reduction"] == result["median_reduction"] == 0.75
    assert result["ships"] is False
    assert compare_packs(full, full)["ships"] is True


async def test_the_eval_takes_the_same_path_as_the_app():
    from app.agents.standin import StandInAgent

    work = item(title="Fix slow search", body="Search is now much faster for everyone.")
    result = await run.judge(
        {"label": "new_software"}, work, StandInAgent("classifier"), StandInAgent("checker"), 0
    )
    assert (result.first, result.second, result.final) == ("maintenance", "new_software", "unclear")
    assert result.asked and result.first_input > 0


def test_reports_are_written_from_saved_answers(tmp_path, monkeypatch):
    for name in ("LATEST", "REPORT", "TOKENS"):
        monkeypatch.setattr(run, name, tmp_path / name)
    rows = [
        outcome("a", "new_software", "maintenance", "maintenance", title="Fix x", url="u"),
        outcome("b", "maintenance", "maintenance", "maintenance", title="Fix y", url="u"),
    ]
    packs = [outcome("a", "new_software", "new_software", "x", first_input=100)]
    saved = {
        "at": "2026-01-01T00:00:00", "split": "held_out", "runs": 1, "models": ["m"],
        "rules_version": "1", "outcomes": [vars(row) for row in rows],
        "packs": {"full": [vars(p) for p in packs], "small": [vars(p) for p in packs]},
    }  # fmt: skip
    run.write_reports(run.build_report(saved))
    assert json.loads((tmp_path / "LATEST").read_text())["app"]["dangerous"] == 1
    assert (
        "| Split174 | 1 of 1 (100%) | 1 of 2 (50%) | 2 of 2 (100%) |"
        in (tmp_path / "REPORT").read_text()
    )
    assert "Total reduction: 0%" in (tmp_path / "TOKENS").read_text()


@pytest.mark.skipif(not CANDIDATES.exists(), reason="not collected yet")
def test_labels_are_made_by_a_person_and_the_split_is_fixed():
    candidates = read_lines(CANDIDATES)
    assert sum(row["split"] == "tuning" for row in candidates) == TUNING
    assert len(candidates) >= 50 and PER_REPO
    assert not any("label" in row for row in candidates)
    assert all(row["reason"] and row["labelled_at"] for row in read_lines(GOLDEN))
