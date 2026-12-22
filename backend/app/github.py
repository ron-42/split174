"""Reads public GitHub repos. Read-only: nothing here can write."""

import asyncio
import re
from datetime import date
from itertools import islice
from typing import Protocol

from github import (
    Auth,
    Github,
    GithubException,
    RateLimitExceededException,
    UnknownObjectException,
)

from app.models import ChangedFile, LinkedIssue, PullRequest

CALLS_AT_ONCE = 4
MAX_PULLS = 200
_REPO = re.compile(r"(?:(?:https?://)?(?:www\.)?github\.com/)?([\w][\w.-]*)/([\w.-]+?)(?:\.git)?/?")
_CLOSES = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
    r"(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|([\w.-]+/[\w.-]+)?#)(\d+)",
    re.I,
)


class BadRepo(Exception):
    pass


class GitHubDown(Exception):
    """GitHub failed in a way that may pass. The message is safe to show."""

    def __init__(self, text: str, next: str = "Wait a few minutes, then retry."):
        super().__init__(text)
        self.next = next


class RepoSource(Protocol):
    async def pull_requests(
        self, repo: str, author: str, date_from: date, date_to: date, numbers: set[int],
        has_tickets: bool = False,
    ) -> list[PullRequest]: ...  # fmt: skip

    def clone_url(self, repo: str) -> str: ...


def parse_repo(text: str) -> str:
    match = _REPO.fullmatch(text.strip())
    if not match or set(match[2]) <= {"."}:
        raise BadRepo("Use a public GitHub repo, like owner/name.")
    return f"{match[1]}/{match[2]}"


def issue_numbers(body: str, repo: str) -> list[int]:
    """Issues a pull request says it closes, in this repo only."""
    found = [
        int(match[3])
        for match in _CLOSES.finditer(body or "")
        if (match[1] or match[2] or repo).lower() == repo.lower()
    ]
    return list(dict.fromkeys(found))


class GitHubSource:
    def __init__(self, token: str = "", client: Github | None = None):
        auth = Auth.Token(token) if token else None
        self._client = client or Github(
            auth=auth, timeout=30, retry=2, user_agent="split174",
            per_page=100,  # fewer calls, because GitHub counts them
        )  # fmt: skip
        self._limit = asyncio.Semaphore(CALLS_AT_ONCE)

    def clone_url(self, repo: str) -> str:
        return f"https://github.com/{repo}.git"

    async def _call(self, work, *args):
        """PyGithub blocks, so it runs in a thread, at most four at a time."""
        async with self._limit:
            try:
                return await asyncio.to_thread(work, *args)
            except UnknownObjectException:
                return None
            except RateLimitExceededException as error:
                raise GitHubDown(
                    "GitHub's hourly limit is used up.",
                    "Add a GITHUB_TOKEN to .env or wait an hour, then retry.",
                ) from error
            except (GithubException, OSError) as error:
                status = getattr(error, "status", "no answer")
                raise GitHubDown(f"GitHub did not answer properly ({status}).") from error

    async def pull_requests(
        self, repo: str, author: str, date_from: date, date_to: date, numbers: set[int],
        has_tickets: bool = False,
    ) -> list[PullRequest]:  # fmt: skip
        """The pull requests a time log points at. Only if it also mentions an issue or a
        ticket do we read everything the author merged in the period, to find who closed it."""
        remote = await self._call(self._client.get_repo, repo)
        if remote is None:
            raise BadRepo(f"GitHub has no public repo called {repo}.")
        query = f"repo:{repo} is:pr is:merged author:{author} merged:{date_from}..{date_to}"

        def search() -> list[int]:
            return [hit.number for hit in islice(self._client.search_issues(query), MAX_PULLS)]

        async def read(wanted: set[int]) -> list[PullRequest]:
            calls = (self._call(_read_pull, remote, repo, n) for n in sorted(wanted))
            return [pull for pull in await asyncio.gather(*calls) if pull is not None]

        pulls = await read(numbers)
        if has_tickets or len(pulls) < len(numbers):
            pulls += await read(set(await self._call(search) or []) - numbers)
        return sorted(pulls, key=lambda pull: pull.number)


def _read_pull(remote, repo: str, number: int) -> PullRequest | None:
    pull = remote.get_pull(number)
    if pull.merged_at is None:
        return None
    body = pull.body or ""
    return PullRequest(
        number=pull.number,
        title=pull.title,
        body=body,
        author=pull.user.login if pull.user else "",
        url=pull.html_url,
        labels=[label.name for label in pull.labels],
        merged_at=pull.merged_at,
        merge_commit=pull.merge_commit_sha,
        commit_count=pull.commits,
        files=[
            ChangedFile(
                path=file.filename,
                additions=file.additions,
                deletions=file.deletions,
                patch=file.patch or "",
            )
            for file in pull.get_files()
        ],
        issues=[issue for n in issue_numbers(body, repo) if (issue := _read_issue(remote, n))],
        comments=[comment.body or "" for comment in pull.get_issue_comments()],
    )


def _read_issue(remote, number: int) -> LinkedIssue | None:
    try:
        issue = remote.get_issue(number)
    except UnknownObjectException:
        return None
    return LinkedIssue(
        number=issue.number,
        title=issue.title,
        body=issue.body or "",
        labels=[label.name for label in issue.labels],
    )
