"""The only moves a case can make."""

from app.models import CaseStatus

MOVES: dict[CaseStatus, set[CaseStatus]] = {
    "draft": {"queued"},
    "queued": {"running", "failed", "cancelled", "interrupted"},
    "running": {"needs_review", "failed", "cancelled", "interrupted"},
    "needs_review": {"finalizing"},
    "finalizing": {"done", "failed", "cancelled", "interrupted"},
    "done": set(),
    "failed": {"queued"},
    "cancelled": set(),
    "interrupted": {"queued"},
}


def sources_of(target: CaseStatus) -> list[CaseStatus]:
    """The states a case may be in just before it moves to `target`."""
    return [state for state, targets in MOVES.items() if target in targets]
