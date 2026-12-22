"""Scores answers against the hand labels. Plain counting, no AI judge."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median

BUCKETS = ("new_software", "maintenance", "other", "unclear")
COSTLY = ("maintenance", "other")


@dataclass(frozen=True)
class Outcome:
    """What one approach said about one pull request in one run."""

    id: str
    label: str
    first: str | None  # Agent B alone, or None if the check failed
    second: str | None  # Agent C, asked only about costly buckets
    final: str  # after both checks, the release check and the rules in code
    asked: bool  # the contractor would get a question
    run: int = 0
    title: str = ""
    url: str = ""
    reason: str = ""
    failure: str = ""
    first_input: int = 0
    tokens: dict = field(default_factory=dict)
    cost: float = 0.0
    seconds: float = 0.0


def is_dangerous(label: str, said: str) -> bool:
    """Really new software, but the app would deduct it all this year."""
    return label == "new_software" and said in COSTLY


def score(pairs: Sequence[tuple[str, str]]) -> dict:
    """`pairs` are (hand label, answer). Every share comes with its counts."""
    by_label = defaultdict(lambda: [0, 0])
    for label, said in pairs:
        by_label[label][0] += label == said
        by_label[label][1] += 1
    return {
        "right": sum(label == said for label, said in pairs),
        "total": len(pairs),
        "dangerous": sum(is_dangerous(label, said) for label, said in pairs),
        "could_be_dangerous": sum(label == "new_software" for label, _ in pairs),
        "decided": sum(said != "unclear" for _, said in pairs),
        "per_bucket": {
            bucket: {"right": by_label[bucket][0], "total": by_label[bucket][1]}
            for bucket in BUCKETS
        },
    }


def title_baseline(title: str) -> str:
    """The dumbest thing that could work: does the title say "fix"?"""
    return "maintenance" if "fix" in title.lower() else "new_software"


def same_across_runs(outcomes: Sequence[Outcome]) -> dict:
    answers = defaultdict(list)
    for outcome in outcomes:
        answers[outcome.id].append(outcome.final)
    repeated = [given for given in answers.values() if len(given) > 1]
    return {"same": sum(len(set(given)) == 1 for given in repeated), "total": len(repeated)}


def compare_packs(full: Sequence[Outcome], small: Sequence[Outcome]) -> dict:
    """First-check input tokens before and after, next to what it did to the answers."""

    def side(outcomes: Sequence[Outcome]) -> dict:
        return score([(o.label, o.first or "unclear") for o in outcomes]) | {
            "input_tokens": sum(o.first_input for o in outcomes),
            "median_input_tokens": median(o.first_input for o in outcomes),
            "cached_tokens": sum(o.tokens.get("cache_read", 0) for o in outcomes),
        }

    before, after = side(full), side(small)
    by_id = {o.id: o.first_input for o in small}
    cuts = [1 - by_id[o.id] / o.first_input for o in full if o.first_input and by_id.get(o.id)]
    return {
        "full": before,
        "small": after,
        "total_reduction": 1 - after["input_tokens"] / before["input_tokens"]
        if before["input_tokens"]
        else None,
        "median_reduction": median(cuts) if cuts else None,
        "ships": after["dangerous"] <= before["dangerous"],
    }
