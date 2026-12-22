"""Connect time entries to pull requests. Hours are never guessed from code size."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.allocate import Share
from app.models import Answer, InvoiceLine, PullRequest, TimeEntry

# https://github.com/owner/name/pull/12, or owner/name#12
_LINK = re.compile(r"(?:github\.com/)?([\w.-]+/[\w.-]+)(?:/(?:pull|issues)/|#)(\d+)", re.I)
_NUMBER = re.compile(r"(?:(?<![\w/&])#|\bPRs?\s*#?|\bpull request\s*#?)(\d+)\b", re.I)
_TICKET = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
_NOT_TICKETS = {"UTF", "ISO", "SHA", "RFC", "HTTP", "ES", "COVID", "MD", "TLS"}


@dataclass(frozen=True)
class Match:
    pr_numbers: list[int]
    missing: list[str]  # references that lead nowhere


@dataclass(frozen=True)
class Refs:
    numbers: list[int]
    tickets: list[str]
    elsewhere: list[str]  # links to other repos. #41 over there is not #41 here.


def find_refs(entry: TimeEntry, repo: str) -> Refs:
    """What an entry mentions, in order, without repeats."""
    text = " ".join([*entry.refs, entry.description])
    links = list(_LINK.finditer(text))
    here = [m for m in links if m[1].lower() == repo.lower()]
    spots = [(m.start(2), int(m[2])) for m in here]
    spots += [(m.start(1), int(m[1])) for m in _NUMBER.finditer(text)]
    numbers = [number for _, number in sorted(spots)]
    tickets = [t for t in _TICKET.findall(text) if t.split("-")[0] not in _NOT_TICKETS]
    elsewhere = [f"{m[1]}#{m[2]}" for m in links if m not in here]
    return Refs(*(list(dict.fromkeys(found)) for found in (numbers, tickets, elsewhere)))


def match_entry(entry: TimeEntry, pulls: Sequence[PullRequest], repo: str) -> Match:
    by_number = {pull.number: pull.number for pull in pulls}
    by_issue: dict[int, list[int]] = {}
    for pull in pulls:
        for issue in pull.issues:
            by_issue.setdefault(issue.number, []).append(pull.number)

    found: list[int] = []
    refs = find_refs(entry, repo)
    missing = list(refs.elsewhere)
    for number in refs.numbers:
        hits = [by_number[number]] if number in by_number else by_issue.get(number, [])
        found += hits
        if not hits:
            missing.append(f"#{number}")
    for ticket in refs.tickets:
        word = re.compile(rf"\b{re.escape(ticket)}\b", re.I)
        hits = [p.number for p in pulls if word.search(p.title) or word.search(p.body)]
        found += hits
        if not hits:
            missing.append(ticket)
    return Match(list(dict.fromkeys(found)), missing)


def doubts(pull: PullRequest, contractor: str, date_from: date) -> list[str]:
    """Reasons a CPA may ask whether this work belongs on this invoice."""
    found = []
    if pull.author and pull.author.lower() != contractor.lower():
        found.append(f"#{pull.number} was opened by {pull.author}, not by {contractor}.")
    if pull.merged_at and pull.merged_at.date() < date_from:
        when = f"{pull.merged_at:%b} {pull.merged_at.day}, {pull.merged_at.year}"
        found.append(f"#{pull.number} was merged on {when}, before the invoice period.")
    return found


def is_hourly(line: InvoiceLine) -> bool:
    """A credit or a fixed fee has no hours for the time log to explain."""
    return line.hours is not None and line.hours > 0


def assign_lines(
    entries: Sequence[TimeEntry], lines: Sequence[InvoiceLine]
) -> dict[str, str | None]:
    """Which invoice line each entry belongs to. None means the contractor must say."""
    hourly = [line.id for line in lines if is_hourly(line)]
    only = hourly[0] if len(hourly) == 1 else None
    return {
        entry.id: entry.line_id if entry.line_id in hourly else (None if entry.line_id else only)
        for entry in entries
    }


def _money_bucket(verdict: str) -> str:
    return "needs_review" if verdict == "unclear" else verdict


def split_parts(items: Sequence[str], mixed: Collection[str]) -> list[tuple[str, str, str | None]]:
    """(part id, item, bucket). A mixed item has two parts, one for each kind of work."""
    parts = []
    for item in items:
        if item in mixed:
            parts += [(f"{item}/{b}", item, b) for b in ("new_software", "maintenance")]
        else:
            parts.append((item, item, None))
    return parts


def needs_split(items: Sequence[str], buckets: Mapping[str, str], mixed: Collection[str]) -> bool:
    return any(item in mixed for item in items) or len({buckets[item] for item in items}) > 1


def hours_add_up(total: Decimal, parts: Collection[str], hours: Mapping[str, Decimal]) -> bool:
    return (
        set(hours) == set(parts)
        and all(value >= 0 for value in hours.values())
        and sum(hours.values()) == total
    )


def resolve_entry(
    entry: TimeEntry,
    item_ids: Sequence[str],
    buckets: Mapping[str, str],
    answer: Answer | None = None,
    mixed: Collection[str] = (),
) -> list[Share]:
    """Turn one entry into shares, using the bucket each of its items ended up in."""
    items = tuple(item_ids)
    if entry.worked_in_us:
        return [Share(entry.id, items, entry.hours, "us_work")]
    if not needs_split(items, buckets, mixed):
        return [Share(entry.id, items, entry.hours, _money_bucket(buckets[items[0]]))]
    if answer and answer.choice == "new_software":
        return [Share(entry.id, items, entry.hours, "new_software")]

    parts = split_parts(items, mixed)
    if not answer or not hours_add_up(entry.hours, [part[0] for part in parts], answer.hours):
        return [Share(entry.id, items, entry.hours, "needs_review")]
    return [
        Share(entry.id, (item,), answer.hours[part], _money_bucket(bucket or buckets[item]))
        for part, item, bucket in parts
        if answer.hours[part] > 0
    ]
