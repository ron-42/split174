"""Reading and saving eval files. A snapshot keeps a pull request exactly as it was labelled."""

import json
from datetime import date
from pathlib import Path

from app.github import GitHubSource
from app.gitrepo import check_release, cloned
from app.models import WorkItem

HERE = Path(__file__).parent
CANDIDATES = HERE / "candidates.jsonl"
GOLDEN = HERE / "golden.jsonl"
SNAPSHOTS = HERE / "prs"
LABELS = {
    "1": ("new_software", "New software, or a fix before release"),
    "2": ("maintenance", "A fix after release that adds nothing new"),
    "3": ("other", "Support, training or other work"),
    "4": ("unclear", "The notice doesn't say, or it is both"),
}


def read_lines(path: Path) -> list[dict]:
    return [json.loads(row) for row in path.read_text().splitlines()] if path.exists() else []


def confirm(what: str) -> None:
    """Paid model calls need a yes from a person."""
    print(what)
    if input('Type "yes" to go on: ').strip().lower() != "yes":
        raise SystemExit("Nothing was run.")


def key(row: dict) -> str:
    return f"{row['repo']}#{row['number']}"


def _path(row: dict) -> Path:
    return SNAPSHOTS / f"{row['repo'].replace('/', '__')}__{row['number']}.json"


def load_item(row: dict) -> WorkItem:
    return WorkItem.model_validate_json(_path(row).read_text())


async def fetch_item(row: dict, source: GitHubSource) -> WorkItem:
    """Read the pull request and run the same release check the app runs, once."""
    if _path(row).exists():
        return load_item(row)
    today = date.today()
    # An author nobody has, so only the pull request asked for comes back.
    [pull] = await source.pull_requests(row["repo"], "ghost", today, today, {row["number"]})
    async with cloned(source.clone_url(row["repo"])) as clone:
        release = await check_release(clone, pull, "tags", [])
    item = WorkItem(
        id=key(row), kind="pr", title=pull.title, body=pull.body, url=pull.url,
        labels=pull.labels, files=pull.files, issues=pull.issues, comments=pull.comments,
        release=release,
    )  # fmt: skip
    SNAPSHOTS.mkdir(exist_ok=True)
    _path(row).write_text(item.model_dump_json(indent=1))
    return item
