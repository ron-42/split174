"""Check in code that an agent's evidence is really in the source, word for word."""

import re

from app.models import Evidence, Verdict, WorkItem
from app.rules import rule_allows

SHORTEST_QUOTE = 12  # characters; shorter ones match by accident


def _squash(text: str) -> str:
    return " ".join(text.split())


def _without_marks(diff: str) -> str:
    """A diff without its leading + and - marks, for quotes copied as plain code."""
    return re.sub(r"^[+\- ]", "", diff, flags=re.M)


def source_texts(item: WorkItem, source: str) -> list[str]:
    if source == "title":
        return [item.title] if item.kind == "pr" else []
    if source == "body":
        return [item.body] if item.kind == "pr" else []
    if source == "time_entry":
        return [item.title, item.body] if item.kind == "time_entry" else []
    if source == "issue":
        return [text for issue in item.issues for text in (issue.title, issue.body)]
    patches = [file.patch for file in item.files]
    return patches + [_without_marks(patch) for patch in patches]


def quote_is_real(evidence: Evidence, item: WorkItem) -> bool:
    quote = _squash(evidence.quote)
    for text in map(_squash, source_texts(item, evidence.source)):
        if quote and (quote == text or (len(quote) >= SHORTEST_QUOTE and quote in text)):
            return True
    return False


def find_problem(verdict: Verdict, item: WorkItem) -> str | None:
    """Why this verdict can't be used, or None if it can."""
    if verdict.item_id != item.id:
        return f"The verdict is for another item ({verdict.item_id})."
    if not rule_allows(verdict.rule_id, verdict.bucket):
        return f"The rule {verdict.rule_id} does not lead to {verdict.bucket}."
    if not verdict.evidence and verdict.bucket != "unclear":
        return "The verdict has no evidence."
    for evidence in verdict.evidence:
        if not quote_is_real(evidence, item):
            return f"A quote is not in the {evidence.source}."
    return None


def locate(evidence: Evidence, item: WorkItem, around: int = 240) -> dict[str, str]:
    """The quote with the text before and after it, so the screen can highlight it."""
    words = r"\s+".join(map(re.escape, evidence.quote.split()))
    for text in source_texts(item, evidence.source):
        if words and (match := re.search(words, text)):
            before = text[max(0, match.start() - around) : match.start()]
            return {
                "source": evidence.source,
                "before": before,
                "quote": match[0],
                "after": text[match.end() : match.end() + around],
            }
    return {"source": evidence.source, "before": "", "quote": evidence.quote, "after": ""}
