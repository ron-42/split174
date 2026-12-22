"""Agent C. A second opinion that never sees the first one."""

from app.agents.base import PromptedItemAgent, make_model
from app.core.pack import PackSize


def make_checker(token: str, pack: PackSize | None = None) -> PromptedItemAgent:
    model = make_model("MODEL_CHECKER", "claude-opus-5-6", effort="medium")
    return PromptedItemAgent("checker", model, token, pack)
