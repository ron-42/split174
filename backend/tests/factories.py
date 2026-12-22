"""Small builders shared by the tests."""

from datetime import UTC, datetime

from app.models import (
    ChangedFile,
    Evidence,
    IntroducedBy,
    LinkedIssue,
    ReleaseCheck,
    Verdict,
    WorkItem,
)

PATCH = "@@ -1,2 +1,2 @@\n def total(items):\n-    return sum(items) + 1\n+    return sum(items)"


def release(state: str = "released") -> ReleaseCheck:
    proof = IntroducedBy(
        commit="a" * 40, date=datetime(2026, 1, 1, tzinfo=UTC), released_in=["v1.0.0"]
    )
    return ReleaseCheck(state=state, reason="", proof=[proof] if state == "released" else [])


def item(state: str | None = "released", **changes) -> WorkItem:
    base = dict(
        id="PR-7",
        kind="pr",
        title="Fix cart total being off by one",
        body="The total was one too high. Fixes #4.",
        files=[ChangedFile(path="cart.py", additions=1, deletions=1, patch=PATCH)],
        issues=[LinkedIssue(number=4, title="Total is wrong", body="It adds 1 to every order.")],
        release=release(state) if state else None,
    )
    return WorkItem(**(base | changes))


def verdict(bucket: str = "maintenance", **changes) -> Verdict:
    rule = {"maintenance": "R3", "new_software": "R1", "other": "R5", "unclear": "R7"}[bucket]
    base = dict(
        item_id="PR-7",
        bucket=bucket,
        rule_id=rule,
        reason="It corrects a wrong total.",
        evidence=[Evidence(source="title", quote="Fix cart total being off by one")],
        confidence="high",
    )
    return Verdict(**(base | changes))
