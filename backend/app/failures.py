"""What went wrong, in plain English, and what to do next."""

from dataclasses import dataclass

from app.agents.base import AgentFailed
from app.core.parse import BadFile
from app.github import BadRepo, GitHubDown


class TooManyFailures(Exception):
    def __init__(self, failed: int, total: int, kind: str):
        super().__init__(f"{failed} of {total} checks failed ({kind})")
        self.failed, self.total, self.kind = failed, total, kind


@dataclass(frozen=True)
class Failure:
    cause: str  # one of metrics.CAUSES
    text: str
    next: str


_AGENT = {
    "bad_key": Failure(
        "bad_key", "The AI provider refused our API key.", "Check the key in .env, then retry."
    ),
    "bad_request": Failure(
        "bug", "The AI provider refused our request.", "Check the model names in .env, then retry."
    ),
    "provider": Failure(
        "ai_provider", "The AI provider had a problem.", "Wait a few minutes, then retry."
    ),
    "timeout": Failure(
        "timeout", "The AI took too long to answer.", "Wait a few minutes, then retry."
    ),
    "bad_output": Failure(
        "bad_output", "The AI's answers couldn't be used.", "Retry. Finished checks are kept."
    ),
    "bad_quote": Failure(
        "bad_output",
        "The AI quoted text that isn't in the source, so we rejected its answers.",
        "Retry. If it happens again, check the prompts.",
    ),
}


def explain(error: BaseException) -> Failure:
    if isinstance(error, TooManyFailures):
        known = _AGENT[error.kind]
        text = f"{known.text} {error.failed} of {error.total} items couldn't be checked."
        return Failure(known.cause, text, known.next)
    if isinstance(error, AgentFailed):
        return _AGENT.get(error.kind, _AGENT["bad_output"])
    if isinstance(error, GitHubDown):
        return Failure("github", str(error), error.next)
    if isinstance(error, BadRepo | BadFile):
        return Failure("bad_input", str(error), "Start a new split with the right file or repo.")
    return Failure(
        "bug", "Something broke on our side.", "Retry. If it happens again, check the logs."
    )
