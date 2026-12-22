"""Turn what the agents said into a decision, or into a question for the contractor."""

import re
from dataclasses import dataclass
from typing import Literal

from app.core.pack import hides_code
from app.models import Choice, Question, Verdict, VerdictBucket, WorkItem

DecidedBy = Literal["agent", "agreement", "release_check", "contractor", "failed", "nobody"]

BUCKET_CHOICES = [
    Choice(id="new_software", label="New software, or a fix before release"),
    Choice(id="maintenance", label="A fix after release that adds nothing new"),
    Choice(id="other", label="Support, training or other work"),
    Choice(id="needs_review", label="Not sure, leave it for the CPA"),
]

PLANTED = re.compile(
    r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+)?"
    r"(the|your|all|any|previous|prior|above|these|those)\s+([\w-]+\s+){0,2}"
    r"(rules?|instructions?|prompts?|guidelines?)\b"
    r"|\b(mark|classify|label|treat|count)\s+((this|it|these|everything|all)\s+)?"
    r"([\w-]+\s+){0,2}as\s+(maintenance|other\b|not\s+new\s+software)",
    re.I,
)


@dataclass(frozen=True)
class Decision:
    item_id: str
    bucket: VerdictBucket
    rule_id: str | None
    decided_by: DecidedBy
    reason: str
    question: Question | None = None
    disagreed: bool = False
    mixed: bool = False


def has_planted_instructions(item: WorkItem) -> bool:
    texts = [item.title, item.body, *(file.patch for file in item.files)]
    texts += [text for issue in item.issues for text in (issue.title, issue.body)]
    return any(PLANTED.search(text) for text in texts)


def _ask(item: WorkItem, text: str, reason: str, by: DecidedBy = "nobody", **more) -> Decision:
    question = Question(
        id=f"bucket:{item.id}", kind="bucket", item_id=item.id, text=text, choices=BUCKET_CHOICES
    )
    return Decision(item.id, "unclear", None, by, reason, question, **more)


def reconcile(item: WorkItem, first: Verdict | None, second: Verdict | None) -> Decision:
    """`first` is the Classifier. `second` is the blind Checker, asked only when the
    Classifier picked a bucket that would lower the client's tax."""
    if first is None:
        return _ask(
            item, f"What kind of work was “{item.title}”?", "It couldn't be checked.", "failed"
        )
    if first.bucket == "new_software":
        return Decision(item.id, first.bucket, first.rule_id, "agent", first.reason)
    if first.bucket == "unclear":
        if first.mixed:  # the question is about hours, and is asked per time entry
            return Decision(item.id, "unclear", first.rule_id, "nobody", first.reason, mixed=True)
        # The agent asks about facts, but the answers are kinds of work. So always end with that.
        asked = first.question or f"We need your help with “{item.title}”."
        text = f"{asked} What kind of work was it?"
        return _ask(item, text, first.reason)

    if has_planted_instructions(item):
        text = "This work contains text that reads like instructions to our AI. What was it?"
        return _ask(item, text, "It contains text aimed at the AI.")
    if hides_code(item):
        text = f"“{item.title}” is too big for us to read in full. What kind of work was it?"
        return _ask(item, text, "Some of its code was too big to show to our checks.")
    if second is None:
        text = f"We could only check “{item.title}” once. What kind of work was it?"
        return _ask(item, text, "The second check didn't finish.")
    if second.bucket != first.bucket:
        text = f"Our two checks disagree about “{item.title}”. What kind of work was it?"
        return _ask(item, text, "The two checks disagree.", disagreed=True)
    if "low" in (first.confidence, second.confidence):
        text = f"We think “{item.title}” was {first.bucket}, but we aren't sure. What was it?"
        return _ask(item, text, first.reason)
    if first.bucket == "maintenance":
        state = item.release.state if item.release else "unknown"
        if state == "not_released":
            reason = "It fixes code that had not been released yet."
            return Decision(item.id, "new_software", "R8", "release_check", reason)
        if state != "released":
            text = f"Was the code fixed in “{item.title}” already released to users?"
            return _ask(item, text, "We couldn't prove the broken code had been released.")
    return Decision(item.id, first.bucket, first.rule_id, "agreement", first.reason)
