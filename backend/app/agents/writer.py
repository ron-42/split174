"""Agent D. Writes the CPA summary. Code rejects any number that isn't in the result."""

import json
from dataclasses import dataclass

from agno.agent import Agent

from app.agents.base import AgentFailed, Reply, ask, load_prompt, make_model
from app.core.summary import invented_numbers, plain_summary


@dataclass
class Summary:
    text: str
    by: str  # "agent" or "template"


class SummaryWriter:
    name = "writer"

    def __init__(self) -> None:
        model = make_model("MODEL_WRITER", "claude-haiku-5-5", effort="low")
        self.model = model.id
        self._agent = Agent(
            id="writer",
            name="writer",
            model=model,
            instructions=load_prompt("writer"),
            telemetry=False,
        )

    async def draft(self, prompt: str) -> Reply:
        return await ask(self._agent, prompt, None)


async def write_summary(writer, facts: dict, on_reply) -> Summary:
    """One try, one retry that names the bad numbers, then the plain template."""
    data = json.dumps(facts, indent=1)
    prompt = f"<result>\n{data}\n</result>"
    for _ in range(2):
        try:
            reply = await writer.draft(prompt)
        except AgentFailed as error:
            on_reply(None, error)
            break
        extra = invented_numbers(reply.content, data)
        on_reply(reply, None if not extra else AgentFailed("bad_number", "Invented a number."))
        if not extra:
            return Summary(reply.content.strip(), "agent")
        prompt += f"\n\nYour last draft used numbers that are not in the result: {extra}."
    return Summary(plain_summary(facts), "template")
