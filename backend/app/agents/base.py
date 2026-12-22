"""What every agent shares: one way to build it, call it, count tokens and fail."""

import asyncio
import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Protocol

import httpx2
from agno.agent import Agent
from agno.models.anthropic import Claude
from agno.models.base import Model
from agno.models.utils import get_model
from agno.run.base import RunStatus
from agno.tools.github import GithubTools
from anthropic import AsyncAnthropic
from pydantic import BaseModel

from app.core.pack import LIMITS_VERSION, PackSize, build_pack
from app.core.quotes import find_problem
from app.models import Verdict, WorkItem
from app.rules import RULES

CALL_SECONDS = 60
CALL_RETRIES = 2  # the SDK adds backoff and jitter, and skips bad keys and bad requests
ITEM_SECONDS = 300  # a whole check, with up to four tool calls
MAX_OUTPUT_TOKENS = 8000  # includes thinking, which these models can't turn off
PROMPTS = Path(__file__).parent.parent / "prompts"
TRANSPORT = None  # tests put a fake network here

# Dollars per million tokens, from platform.claude.com/docs/en/about-claude/pricing
# on 23 December 2026. Cache writes are the 5-minute kind.
PRICES = {
    "claude-opus-5-6": {"input": "4", "output": "20", "cache_read": "0.20", "cache_write": "5"},
    "claude-sonnet-5-6": {
        "input": "2",
        "output": "10",
        "cache_read": "0.10",
        "cache_write": "2.50",
    },
    # For prompts up to 100,000 tokens. Ours are far smaller.
    "claude-haiku-5-5": {
        "input": "0.10",
        "output": "0.50",
        "cache_read": "0.01",
        "cache_write": "0.125",
    },
}
KINDS = ("input", "output", "cache_read", "cache_write")


@dataclass
class Usage:
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KINDS, 0))
    first_input: int = 0  # everything the first call read, cached or not
    seconds: float = 0.0


@dataclass
class Reply:
    content: BaseModel | str
    model: str
    usage: Usage

    @property
    def tokens(self) -> dict[str, int]:
        return self.usage.tokens

    @property
    def first_input(self) -> int:
        return self.usage.first_input

    @property
    def cost(self) -> Decimal | None:
        return cost_of(self.model, self.usage.tokens)


class AgentFailed(Exception):
    """kind: bad_key, bad_request, provider, timeout, bad_output or bad_quote."""

    def __init__(self, kind: str, detail: str, usage: Usage | None = None):
        super().__init__(detail)
        self.kind = kind
        self.usage = usage or Usage()


class ItemAgent(Protocol):
    """Anything that can judge a work item: a real agent or a stand-in."""

    name: str
    model: str
    version: str

    async def check(self, item: WorkItem) -> Reply: ...


def cost_of(model: str, tokens: dict[str, int]) -> Decimal | None:
    """Agno doesn't fill in cost, so we work it out. None means the price isn't known."""
    if model not in PRICES:
        return None
    return sum(Decimal(PRICES[model][kind]) * tokens[kind] for kind in KINDS) / 1_000_000


def make_model(env: str, default: str, effort: str) -> Model:
    name = os.environ.get(env) or default
    if ":" in name:  # another provider, like "openai:gpt-5"; its package must be installed
        return get_model(name)
    client = AsyncAnthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY") or "missing",
        timeout=CALL_SECONDS,
        max_retries=CALL_RETRIES,
        http_client=httpx2.AsyncClient(transport=TRANSPORT) if TRANSPORT else None,
    )
    return Claude(
        id=name,
        async_client=client,
        max_tokens=MAX_OUTPUT_TOKENS,
        cache_system_prompt=True,
        output_config={"effort": effort},
    )


def load_prompt(name: str) -> str:
    rules = "\n".join(
        f"- {rule.id} ({' or '.join((rule.bucket, *rule.also))}): {rule.text}"
        for rule in RULES.values()
    )
    return (PROMPTS / f"{name}.md").read_text().replace("{rules}", rules)


def github_tools(token: str) -> list[GithubTools]:
    if not token:
        return []  # the agents still work, they just can't look up parts that were trimmed
    # GithubTools can write and even delete repos unless it is told not to.
    return [
        GithubTools(
            access_token=token,
            read_only=True,
            include_tools=["get_issue", "get_pull_request_changes"],
        )
    ]


def _add_usage(usage: Usage, out) -> None:
    metrics = getattr(out, "metrics", None)
    names = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    for kind, name in zip(KINDS, names, strict=True):
        usage.tokens[kind] += getattr(metrics, name, 0) or 0
    if not usage.first_input:
        calls = [m for m in out.messages or [] if m.role == "assistant" and m.metrics]
        if calls:
            first = calls[0].metrics
            usage.first_input = (
                (first.input_tokens or 0)
                + (first.cache_read_tokens or 0)
                + (first.cache_write_tokens or 0)
            )


def _provider_failure(text: str, usage: Usage) -> AgentFailed:
    """Agno hands API errors back as text that starts with the HTTP status."""
    status = int(match[0]) if (match := re.match(r"\d{3}\b", text)) else 0
    if status in (401, 403):
        return AgentFailed("bad_key", "The AI provider refused the API key.", usage)
    if status in (400, 404, 413, 422):
        return AgentFailed("bad_request", f"The AI provider refused the request ({status}).", usage)
    return AgentFailed(
        "provider", f"The AI provider didn't answer ({status or 'no reply'}).", usage
    )


async def ask(agent: Agent, prompt: str, schema: type[BaseModel] | None, **inputs) -> Reply:
    """One question to one agent. A reply that doesn't fit the schema gets one more try."""
    usage = Usage()
    began = time.monotonic()
    try:
        async with asyncio.timeout(ITEM_SECONDS):
            for _ in range(2):
                out = await agent.arun(prompt, **inputs)
                _add_usage(usage, out)
                if out.status == RunStatus.error:
                    raise _provider_failure(str(out.content), usage)
                if isinstance(out.content, schema or str) and out.content:
                    usage.seconds = time.monotonic() - began
                    return Reply(out.content, agent.model.id, usage)
    except TimeoutError:
        raise AgentFailed("timeout", "The AI took too long to answer.", usage) from None
    raise AgentFailed("bad_output", "The AI's answer didn't fit the expected format.", usage)


class PromptedItemAgent:
    """Agents B and C: a prompt, a model, two read-only tools and a Verdict to fill in."""

    def __init__(self, name: str, model: Model, token: str, pack: PackSize | None = None):
        prompt = load_prompt(name)
        self.name = name
        self.model = model.id
        # Until experiments/tokens.md shows the small pack is as safe, the full one is used.
        self.pack: PackSize = pack or os.environ.get("EVIDENCE_PACK") or "full"
        self.version = hashlib.sha256(
            f"{self.pack}\n{LIMITS_VERSION}\n{prompt}".encode()
        ).hexdigest()[:12]
        self._agent = Agent(
            id=name,
            name=name,
            model=model,
            instructions=prompt,
            tools=github_tools(token),
            tool_call_limit=4,
            output_schema=Verdict,
            telemetry=False,
        )

    async def check(self, item: WorkItem) -> Reply:
        reply = await ask(self._agent, build_pack(item, self.pack), Verdict)
        if problem := find_problem(reply.content, item):
            kind = "bad_quote" if "quote" in problem else "bad_output"
            raise AgentFailed(kind, problem, reply.usage)
        return reply
