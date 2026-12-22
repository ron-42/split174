"""Picks the pull requests to label. It only saves which ones, never what they are.

Run once: python -m evals.collect
The sample is random with a fixed seed, so nobody can choose easy ones.
"""

import json
import os
import random
from pathlib import Path

from github import Auth, Github

HERE = Path(__file__).parent
CANDIDATES = HERE / "candidates.jsonl"
REPOS = [
    "pallets/click",
    "encode/httpx",
    "Textualize/rich",
    "simonw/datasette",
    "python-attrs/attrs",
    "encode/starlette",
    "fastapi/typer",
    "marshmallow-code/marshmallow",
]
PER_REPO = 9
TUNING = 20
SEED = 174


def main() -> None:
    if CANDIDATES.exists():
        raise SystemExit(f"{CANDIDATES.name} already exists. Labels depend on it, so it stays.")
    token = os.environ.get("GITHUB_TOKEN")
    client = Github(auth=Auth.Token(token) if token else None, user_agent="split174", per_page=100)
    dice = random.Random(SEED)
    chosen = []
    for repo in REPOS:
        pulls = client.get_repo(repo).get_pulls(state="closed", sort="updated", direction="desc")
        recent = pulls.get_page(0)
        merged = [p for p in recent if p.merged_at and p.user and p.user.type != "Bot"]
        merged.sort(key=lambda pull: pull.number)
        for pull in dice.sample(merged, min(PER_REPO, len(merged))):
            chosen.append({"repo": repo, "number": pull.number, "url": pull.html_url})
        print(f"{repo}: {len(merged)} merged, picked {min(PER_REPO, len(merged))}")
    dice.shuffle(chosen)
    for place, row in enumerate(chosen):
        row["split"] = "tuning" if place < TUNING else "held_out"
    CANDIDATES.write_text("".join(json.dumps(row) + "\n" for row in chosen))
    print(f"{len(chosen)} candidates saved")


if __name__ == "__main__":
    main()
