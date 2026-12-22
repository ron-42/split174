"""Runs git on a contractor's public repo. Never checks out files, never runs their code."""

import asyncio
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from app.core.files import is_product_code
from app.core.release import (
    Hunks,
    decide,
    is_release_tag,
    parse_hunks,
    released_by_date,
    unknown,
)
from app.models import IntroducedBy, PullRequest, ReleaseCheck, ReleaseMode

CLONE_SECONDS = 120
COMMAND_SECONDS = 30
MAX_CLONE_MB = 500
MAX_BLAMED_RANGES = 200
_SHA = re.compile(r"[0-9a-f]{40}")

# A clean environment: no user config, no hooks, no password prompts, no odd transports.
_ENV = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ALLOW_PROTOCOL": "https:file",
    "LC_ALL": "C",
}


class GitError(Exception):
    pass


class CloneTooLarge(GitError):
    pass


async def _run(*command: str, seconds: float) -> str:
    process = await asyncio.create_subprocess_exec(
        *command, env=_ENV, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), seconds)
    except TimeoutError:
        raise GitError(f"git took longer than {seconds:.0f} seconds") from None
    finally:
        if process.returncode is None:  # timed out or cancelled
            process.kill()
            await process.wait()
    if process.returncode != 0:
        raise GitError(err.decode(errors="replace").strip()[-300:] or "git failed")
    return out.decode(errors="replace")


async def _git(clone: Path, *args: str) -> str:
    return await _run("git", "-C", str(clone), *args, seconds=COMMAND_SECONDS)


@asynccontextmanager
async def cloned(url: str, max_mb: int = MAX_CLONE_MB) -> AsyncIterator[Path]:
    """A temporary bare clone: history only, no working files, so no hooks or filters run."""
    folder = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="split174-"))
    clone = folder / "repo.git"
    # ulimit counts 512-byte blocks and stops git from writing any larger file.
    limited = ["sh", "-c", 'ulimit -f "$0" && exec "$@"', str(max_mb * 2048)]
    try:
        try:
            await _run(
                *limited, "git", "-c", "core.hooksPath=/dev/null",
                "clone", "--quiet", "--bare", "--no-recurse-submodules", "--", url, str(clone),
                seconds=CLONE_SECONDS,
            )  # fmt: skip
        except GitError as error:
            if re.search(r"signal 25|file too large|index-pack|SIGXFSZ|unpack", str(error), re.I):
                raise CloneTooLarge(f"The repo is larger than {max_mb} MB.") from error
            raise
        yield clone
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)


async def _find_base(clone: Path, pull: PullRequest) -> str:
    """The commit just before the pull request landed."""
    parents = (await _git(clone, "rev-list", "--parents", "-n", "1", pull.merge_commit)).split()[1:]
    if not parents:
        raise GitError("the pull request is the first commit")
    if len(parents) == 1 and pull.commit_count > 1:
        # One parent and many commits: squashed into one commit, or rebased as several?
        # A squash touches every file of the pull request by itself.
        names = await _git(clone, "diff", "--name-only", "-z", parents[0], pull.merge_commit)
        if set(names.split("\0")) - {""} != {file.path for file in pull.files}:
            return (
                await _git(clone, "rev-parse", f"{pull.merge_commit}~{pull.commit_count}")
            ).strip()
    return parents[0]


def _ranges(files: dict[str, Hunks]) -> list[tuple[str, int, int]]:
    changed = [(path, a, n) for path, hunks in files.items() for a, n in hunks.changed]
    if changed:
        return changed
    # The fix only added lines, so look at the line it was added after.
    return [(path, max(a, 1), 1) for path, hunks in files.items() for a in hunks.added_after]


async def _blame(clone: Path, base: str, ranges: list[tuple[str, int, int]]) -> set[str]:
    limit = asyncio.Semaphore(4)

    async def one(path: str, first: int, count: int) -> list[str]:
        async with limit:
            out = await _git(
                clone, "blame", "--porcelain", "-w", "-L", f"{first},+{count}", base, "--", path
            )
        return re.findall(r"^([0-9a-f]{40}) \d+ \d+", out, re.M)

    found = await asyncio.gather(*(one(*r) for r in ranges[:MAX_BLAMED_RANGES]))
    return {commit for commits in found for commit in commits}


async def _commit_date(clone: Path, commit: str) -> datetime:
    stamp = await _git(clone, "show", "-s", "--format=%ct", commit)
    return datetime.fromtimestamp(int(stamp), UTC)


async def _tags(clone: Path, containing: str) -> dict[str, datetime]:
    """Release tags that contain a commit, with their dates."""
    out = await _git(
        clone, "for-each-ref", f"--contains={containing}",
        "--format=%(creatordate:unix) %(refname:short)", "refs/tags",
    )  # fmt: skip
    rows = (row.split(" ", 1) for row in out.splitlines() if not row.startswith(" "))
    return {name: datetime.fromtimestamp(int(at), UTC) for at, name in rows if is_release_tag(name)}


async def check_release(
    clone: Path, pull: PullRequest, mode: ReleaseMode, dates: list[date]
) -> ReleaseCheck:
    if not _SHA.fullmatch(pull.merge_commit or ""):
        return unknown("The pull request has no merge commit to look at.")
    try:
        return await _check(clone, pull, mode, dates)
    except GitError as error:
        return unknown(f"Git could not trace this change: {error}")


async def _check(
    clone: Path, pull: PullRequest, mode: ReleaseMode, dates: list[date]
) -> ReleaseCheck:
    if mode == "manual_dates" and not dates:
        return unknown("No release dates were given.")
    if mode == "tags":
        names = (await _git(clone, "tag", "--list")).splitlines()
        if not any(map(is_release_tag, names)):
            return unknown("The repo has no release tags.")

    fix = pull.merge_commit
    base = await _find_base(clone, pull)
    diff = await _git(
        clone, "-c", "core.quotepath=off", "diff", "-U0", "-M", "--no-ext-diff", "--no-textconv",
        "--no-color", "--src-prefix=a/", "--dst-prefix=b/", base, fix,
    )  # fmt: skip
    files = {path: hunks for path, hunks in parse_hunks(diff).items() if is_product_code(path)}
    fixed_at = await _commit_date(clone, fix)
    has_fix = await _tags(clone, fix) if mode == "tags" else {}

    async def trace(commit: str) -> IntroducedBy:
        introduced = await _commit_date(clone, commit)
        if mode == "tags":
            tags = await _tags(clone, commit)
            # A tag that also contains the fix never shipped the bug.
            releases = [t for t, at in tags.items() if t not in has_fix and at <= fixed_at]
        else:
            releases = released_by_date(introduced.date(), fixed_at.date(), mode, dates)
        return IntroducedBy(commit=commit, date=introduced, released_in=releases[:5])

    commits = await _blame(clone, base, _ranges(files))
    return decide(await asyncio.gather(*map(trace, sorted(commits))))
