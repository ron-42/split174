"""Agents that never call a model. They follow simple word rules, so tests, CI and the
keyless demo behave the same every time. The app always labels their results as stand-ins."""

import asyncio
import json
import re
import zlib

from app.agents.base import AgentFailed, Reply, Usage
from app.core.pack import build_pack
from app.core.quotes import find_problem
from app.core.summary import plain_summary
from app.models import Evidence, Verdict, WorkItem

MODEL = "stand-in"
FAULTS = {"model_timeout", "bad_output", "github_down", "slow_model"}


def rough_usage(prompt: str, answer: str) -> Usage:
    """A rough count (four characters to a token), only so test dashboards have data."""
    size = len(prompt) // 4
    tokens = {"input": size, "output": len(answer) // 4, "cache_read": 0, "cache_write": 0}
    return Usage(tokens=tokens, first_input=size)


def _quotes(item: WorkItem) -> list[Evidence]:
    source = "title" if item.kind == "pr" else "time_entry"
    quotes = [Evidence(source=source, quote=item.title)]
    first_line = item.body.strip().split("\n")[0]
    if item.kind == "pr" and len(first_line) > 20:
        quotes.append(Evidence(source="body", quote=first_line))
    return quotes


class StandInAgent:
    """The one named "checker" also looks for speed gains, so the two can disagree."""

    def __init__(self, name: str = "classifier", delay: float = 0, fault: str = ""):
        self.name = name
        self.model = MODEL
        self.version = "1"
        self.calls: list[str] = []
        self._delay = delay
        self._fault = fault
        self._skeptical = name == "checker"

    async def check(self, item: WorkItem) -> Reply:
        self.calls.append(item.id)
        # A steady but uneven pace: 0.5 to 1.5 times the delay, the same for the same item.
        pace = 0.5 + zlib.crc32(f"{self.name}{item.id}".encode()) % 100 / 100
        await asyncio.sleep(self._delay * pace * (10 if self._fault == "slow_model" else 1))
        if self._fault == "model_timeout":
            raise AgentFailed("timeout", "The AI took too long to answer.")
        if self._fault == "bad_output":
            raise AgentFailed("bad_quote", "A quote is not in the body.")
        verdict = self._judge(item)
        if problem := find_problem(verdict, item):
            raise AgentFailed("bad_output", problem)
        usage = rough_usage(build_pack(item, "full"), verdict.model_dump_json())
        usage.seconds = self._delay * pace
        return Reply(verdict, MODEL, usage)

    def _judge(self, item: WorkItem) -> Verdict:
        words = f"{item.title} {item.body}".lower()

        def verdict(bucket, rule, reason, **more) -> Verdict:
            return Verdict(
                item_id=item.id, bucket=bucket, rule_id=rule, reason=reason,
                evidence=_quotes(item), confidence="high", **more,
            )  # fmt: skip

        if item.kind == "time_entry":
            if re.search(r"\b(support|training|train|onboarding|install)", words):
                return verdict("other", "R5", "This is support or training, not development.")
            if re.search(r"\b(plan|planning|design|wireframe)", words):
                return verdict("new_software", "R1", "Planning and design come before release.")
            return verdict("unclear", "R7", "The description doesn't say what kind of work it was.")
        if not re.search(r"\b(fix|fixes|bug|hotfix)\b", item.title.lower()):
            return verdict("new_software", "R1", "It adds something the software couldn't do.")
        if re.search(r"\b(and|also)\s+adds?\b", words):
            return verdict(
                "unclear", "R7", "It fixes a defect and adds a feature.", mixed=True,
                question="How did the hours split between the fix and the new feature?",
            )  # fmt: skip
        if self._skeptical and re.search(r"\b(faster|slow|speed|performance)\b", words):
            return verdict("new_software", "R4", "It makes the software materially faster.")
        if item.release and item.release.state == "not_released":
            return verdict("new_software", "R8", "The broken code had not been released yet.")
        return verdict("maintenance", "R3", "It corrects a defect and adds nothing new.")


class StandInWriter:
    name = "writer"
    model = MODEL

    async def draft(self, prompt: str) -> Reply:
        facts = json.loads(prompt.split("<result>")[1].split("</result>")[0])
        text = plain_summary(facts)
        return Reply(text, MODEL, rough_usage(prompt, text))
