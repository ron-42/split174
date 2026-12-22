"""Decide whether the code a fix changed had already been released. No git here, only facts."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from app.models import IntroducedBy, ReleaseCheck, ReleaseMode

_PRERELEASE = re.compile(r"(alpha|beta|rc|dev|pre|preview|nightly|canary|snapshot)", re.I)
_VERSION = re.compile(r"\d+\.\d+")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def is_release_tag(name: str) -> bool:
    return bool(_VERSION.search(name)) and not _PRERELEASE.search(name)


@dataclass
class Hunks:
    """Where a diff touched the old version of one file."""

    changed: list[tuple[int, int]] = field(default_factory=list)  # (first line, how many)
    added_after: list[int] = field(default_factory=list)  # new lines went in after this one


def parse_hunks(diff: str) -> dict[str, Hunks]:
    """Read a `git diff -U0`. Files that are new in the diff have no old lines, so skip them."""
    files: dict[str, Hunks] = {}
    current: Hunks | None = None
    old_left = new_left = 0
    for text in diff.splitlines():
        if old_left or new_left:  # inside a hunk, where "--- x" can be a removed line
            if text.startswith("-"):
                old_left -= 1
            elif text.startswith("+"):
                new_left -= 1
            continue
        if text.startswith("--- "):
            path = text[4:].rstrip("\t")
            current = None if path == "/dev/null" else files.setdefault(path[2:], Hunks())
        elif match := _HUNK.match(text):
            first, old_left = int(match[1]), int(match[2] or 1)
            new_part = text.split(" ")[2]
            new_left = int(new_part.split(",")[1]) if "," in new_part else 1
            if current is None:
                continue
            if old_left:
                current.changed.append((first, old_left))
            else:
                current.added_after.append(first)
    return files


def released_by_date(
    introduced: date, fixed: date, mode: ReleaseMode, dates: Sequence[date]
) -> list[str]:
    """Which releases shipped a commit, for repos that don't tag them."""
    if mode == "deploy_on_merge":
        went_live = max(introduced, min(dates)) if dates else introduced
        return [f"live from {went_live}"] if went_live <= fixed else []
    return [f"released {day}" for day in sorted(dates) if introduced <= day < fixed]


def decide(proof: Sequence[IntroducedBy]) -> ReleaseCheck:
    proof = sorted(proof, key=lambda p: p.date)
    shipped = [p for p in proof if p.released_in]
    if not proof:
        return unknown("The fix changed no existing source lines, so there is nothing to trace.")
    if len(shipped) == len(proof):
        state, reason = "released", "All the code this change touched was already released."
    elif not shipped:
        state, reason = "not_released", "None of the code this change touched had been released."
    else:
        state = "mixed"
        reason = f"{len(shipped)} of {len(proof)} earlier commits had been released."
    return ReleaseCheck(state=state, reason=reason, proof=proof)


def unknown(reason: str) -> ReleaseCheck:
    return ReleaseCheck(state="unknown", reason=reason)
