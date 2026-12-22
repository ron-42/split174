"""Agent E. Answers a client's question from one case, or passes it to a person."""

import json
import re
from typing import Literal

from agno.agent import Agent
from pydantic import BaseModel

from app.agents.base import Reply, ask, load_prompt, make_model
from app.agents.standin import MODEL, rough_usage
from app.core.reconcile import PLANTED
from app.core.summary import invented_numbers
from app.rules import RULES

_ADVICE = re.compile(
    r"\b(should|shall|must|may|can)\s+(i|we|they|my|our|the client)\b.*\b(file|claim|deduct|amend|"
    r"report|elect|write off|pay|do)\b|\btax advice\b|\bwhat would you (do|recommend|advise)\b",
    re.I | re.S,
)


class Pointer(BaseModel):
    kind: Literal["line", "item", "rule"]
    id: str


class CaseAnswer(BaseModel):
    can_answer: bool
    answer: str
    points_to: list[Pointer]


def needs_a_person(question: str) -> bool:
    """Checked in code before any model sees the question."""
    return bool(_ADVICE.search(question) or PLANTED.search(question))


def is_grounded(answer: CaseAnswer, facts: dict) -> bool:
    """The answer points at real things in this case and uses only this case's numbers."""
    known = {
        "line": {line["id"] for line in facts["lines"]},
        "item": {item["id"] for item in facts["items"]},
        "rule": set(RULES),
    }
    return (
        answer.can_answer
        and bool(answer.answer.strip())
        and bool(answer.points_to)
        and all(pointer.id in known[pointer.kind] for pointer in answer.points_to)
        and not invented_numbers(answer.answer, json.dumps([facts, sorted(RULES)]))
    )


class AnswerAgent:
    name = "answer"

    def __init__(self) -> None:
        model = make_model("MODEL_ANSWER", "claude-haiku-5-5", effort="low")
        self.model = model.id
        self._agent = Agent(
            id="answer",
            name="answer",
            model=model,
            instructions=load_prompt("answer"),
            output_schema=CaseAnswer,
            telemetry=False,
        )

    async def answer(self, question: str, facts: dict) -> Reply:
        prompt = json.dumps({"case": facts, "question": question}, indent=1)
        return await ask(self._agent, prompt, CaseAnswer)


class StandInAnswerer:
    """Finds the work item or rule that shares the most words with the question."""

    name = "answer"
    model = MODEL

    async def answer(self, question: str, facts: dict) -> Reply:
        words = set(re.findall(r"[a-z]{4,}", question.lower())) - {"what", "this", "that", "work"}
        best, score = None, 0
        for item in facts["items"]:
            shared = len(words & set(re.findall(r"[a-z]{4,}", item["title"].lower())))
            if shared > score:
                best, score = item, shared
        if best is None:
            result = CaseAnswer(can_answer=False, answer="", points_to=[])
        else:
            pointers = [Pointer(kind="item", id=best["id"])]
            if best["rule_id"]:
                pointers.append(Pointer(kind="rule", id=best["rule_id"]))
            text = f'"{best["title"]}" is in {best["bucket_name"]}. {best["reason"]}'
            result = CaseAnswer(can_answer=True, answer=text, points_to=pointers)
        return Reply(result, MODEL, rough_usage(question + json.dumps(facts), result.answer))
