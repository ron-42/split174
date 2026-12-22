"""The text an agent gets to read about one work item."""

import hashlib
from typing import Literal

from app.core.files import is_noise, is_product_code
from app.models import ChangedFile, WorkItem

PackSize = Literal["small", "full"]

CONTEXT_LINES = 2
MAX_LINES_PER_FILE = 120
MAX_DIFF_CHARS = 14_000
MAX_BODY_CHARS = 3_000
MAX_ISSUE_CHARS = 800
# Limits for the full pack. One pull request can hold megabytes, and we pay for every character.
MAX_FULL_DIFF_CHARS = 120_000  # about 35,000 tokens
MAX_FULL_TEXT_CHARS = 20_000
LIMITS_VERSION = "2"  # part of the cache key, so change it when a limit changes
NOT_SHOWN = "[changes not shown]"


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n[{len(text) - limit} more characters not shown]"


def _trim_patch(patch: str) -> str:
    """Keep changed lines and a little context around them."""
    rows = patch.splitlines()
    changed = [n for n, row in enumerate(rows) if row[:1] in "+-" and row]
    keep = {n + near for n in changed for near in range(-CONTEXT_LINES, CONTEXT_LINES + 1)}
    kept = [row for n, row in enumerate(rows) if n in keep or row.startswith("@@")]
    if len(kept) > MAX_LINES_PER_FILE:
        hidden = len(kept) - MAX_LINES_PER_FILE
        kept = [*kept[:MAX_LINES_PER_FILE], f"[{hidden} more lines not shown]"]
    return "\n".join(kept)


def _reads_everything(file: ChangedFile) -> bool:
    """GitHub leaves out the diff of very large files without saying so."""
    return bool(file.patch) or not file.additions + file.deletions


def hides_code(item: WorkItem) -> bool:
    """Was some of the product code too big to show? Then a feature could be hiding in it."""
    code = [file for file in item.files if is_product_code(file.path)]
    total = sum(len(file.path) + len(file.patch) + 5 for file in code)
    return total > MAX_FULL_DIFF_CHARS or not all(map(_reads_everything, code))


def _full_diffs(files: list[ChangedFile]) -> str:
    """Product code first, so tests and docs are what gets cut. Nobody wrote a lockfile by hand,
    so only its name is shown."""
    parts, used = [], 0
    for file in sorted(files, key=lambda file: not is_product_code(file.path)):
        text = f"--- {file.path}\n{file.patch}"
        too_long = used + len(text) + 1 > MAX_FULL_DIFF_CHARS
        if is_noise(file.path) or too_long or not _reads_everything(file):
            parts.append(f"--- {file.path}\n{NOT_SHOWN}")
            continue
        parts.append(text)
        used += len(text) + 1
    return "\n".join(parts)


def _diffs(files: list[ChangedFile], size: PackSize) -> str:
    if size == "full":
        return _full_diffs(files)
    parts, used = [], 0
    for file in files:
        if is_noise(file.path):
            continue
        text = f"--- {file.path}\n{_trim_patch(file.patch)}"
        if used + len(text) > MAX_DIFF_CHARS:
            parts.append(f"--- {file.path}\n{NOT_SHOWN}")
            continue
        parts.append(text)
        used += len(text)
    return "\n".join(parts)


def _release(item: WorkItem) -> str:
    if item.release is None:
        return "Release check: not available, because there is no pull request."
    tags = sorted({tag for proof in item.release.proof for tag in proof.released_in})
    shipped = f" Seen in: {', '.join(tags[:5])}." if tags else ""
    return f"Release check: {item.release.state}. {item.release.reason}{shipped}"


def build_pack(item: WorkItem, size: PackSize) -> str:
    """Repo text goes inside tags whose name depends on the text itself, so nobody
    can write a closing tag into a pull request and step outside."""
    tag = "untrusted-" + hashlib.sha256(item.model_dump_json().encode()).hexdigest()[:12]

    def box(source: str, text: str) -> str:
        return f'<{tag} source="{source}">\n{text}\n</{tag}>' if text.strip() else ""

    small = size == "small"
    kind = "pull request" if item.kind == "pr" else "time entry without a pull request"
    files = "\n".join(f"{f.path} +{f.additions} -{f.deletions}" for f in item.files)
    body = _cut(item.body, MAX_BODY_CHARS if small else MAX_FULL_TEXT_CHARS)
    issues = "\n\n".join(
        f"#{i.number} {i.title}\n{_cut(i.body, MAX_ISSUE_CHARS if small else MAX_FULL_TEXT_CHARS)}"
        for i in item.issues
    )
    is_pr = item.kind == "pr"
    parts = [
        f"Work item: {item.id} ({kind})",
        _release(item),
        box("title" if is_pr else "time_entry", item.title),
        box("labels", ", ".join(item.labels)),
        box("body" if is_pr else "time_entry", body),
        box("issue", issues),
        box("files", files),
        box("diff", _diffs(item.files, size)),
        "" if small else box("comments", _cut("\n\n".join(item.comments), MAX_FULL_TEXT_CHARS)),
    ]
    return "\n\n".join(part for part in parts if part)
