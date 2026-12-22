"""Agent B. Puts each work item in a bucket, with a rule and word-for-word quotes."""

from app.agents.base import PromptedItemAgent, make_model
from app.core.pack import PackSize


def make_classifier(token: str, pack: PackSize | None = None) -> PromptedItemAgent:
    model = make_model("MODEL_CLASSIFIER", "claude-sonnet-5-6", effort="medium")
    return PromptedItemAgent("classifier", model, token, pack)
