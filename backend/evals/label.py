"""Shows one pull request at a time and saves your label and reason.

Run: make label
Only a person labels. Nothing here suggests an answer or shows what the app would say.
"""

import asyncio
import json
import os
import textwrap
from datetime import UTC, datetime

from app.github import BadRepo, GitHubDown, GitHubSource
from app.models import WorkItem
from evals.data import CANDIDATES, GOLDEN, LABELS, fetch_item, key, read_lines

LINES_PER_FILE = 40


def show(item: WorkItem, place: str) -> None:
    print("\n" + "=" * 80 + f"\n{place}  {item.id}\n{item.title}\n{item.url}\n")
    if item.labels:
        print("Repo's own labels:", ", ".join(item.labels))
    print(textwrap.shorten(item.body, 2500, placeholder=" [...]") or "(no description)")
    for issue in item.issues:
        print(f"\nIssue #{issue.number}: {issue.title}\n{textwrap.shorten(issue.body, 600)}")
    print(f"\nRelease check: {item.release.state}. {item.release.reason}")
    for file in item.files:
        rows = file.patch.splitlines()
        print(f"\n--- {file.path}  +{file.additions} -{file.deletions}")
        print("\n".join(rows[:LINES_PER_FILE]))
        if len(rows) > LINES_PER_FILE:
            print(f"[{len(rows) - LINES_PER_FILE} more lines, open the link to see them]")


def ask() -> tuple[str, str] | None:
    """The label and the reason, or None to skip."""
    print()
    for number, (_, meaning) in LABELS.items():
        print(f"  {number}  {meaning}")
    print("  s  skip     q  save and quit")
    while (choice := input("Label: ").strip().lower()) not in (*LABELS, "s", "q"):
        pass
    if choice == "q":
        raise SystemExit("Saved. Run it again to carry on.")
    if choice == "s":
        return None
    while not (reason := input("Why, in one line: ").strip()):
        print("A reason is needed. It is what makes the label worth something later.")
    return LABELS[choice][0], reason


async def main() -> None:
    source = GitHubSource(os.environ.get("GITHUB_TOKEN", ""))
    candidates = read_lines(CANDIDATES)
    done = {key(row) for row in read_lines(GOLDEN)}
    for row in candidates:
        if key(row) in done:
            continue
        try:
            item = await fetch_item(row, source)
        except (GitHubDown, BadRepo, ValueError) as error:
            raise SystemExit(f"{error} Is GITHUB_TOKEN set in .env?") from None
        show(item, f"{len(done) + 1} of {len(candidates)}")
        if answer := ask():
            label, reason = answer
            at = datetime.now(UTC).isoformat(timespec="seconds")
            saved = row | {"label": label, "reason": reason, "labelled_at": at}
            with GOLDEN.open("a") as file:
                file.write(json.dumps(saved) + "\n")
            done.add(key(row))
    print("That was the last one.")


if __name__ == "__main__":
    asyncio.run(main())
