"""Turning PyGithub objects into our own, with a fake GitHub."""

from datetime import UTC, date, datetime
from types import SimpleNamespace as NS

import pytest
from github import RateLimitExceededException

from app.failures import explain
from app.github import BadRepo, GitHubDown, GitHubSource, issue_numbers, parse_repo


@pytest.mark.parametrize(
    "text",
    ["acme/shop", "https://github.com/acme/shop", "https://github.com/acme/shop.git", "acme/shop/"],
)
def test_repo_names(text):
    assert parse_repo(text) == "acme/shop"


@pytest.mark.parametrize(
    "text", ["", "shop", "https://gitlab.com/a/b", "--upload-pack=x/y", "a/../b", "a/b;rm", "a/.."]
)
def test_bad_repo_names_are_refused(text):
    with pytest.raises(BadRepo):
        parse_repo(text)


def test_issue_numbers_from_closing_words():
    body = "Fixes #4, closes acme/shop#5. Resolves https://github.com/acme/shop/issues/6. See #7."
    assert issue_numbers(body, "acme/shop") == [4, 5, 6]
    assert issue_numbers("Fixes other/repo#9", "acme/shop") == []


class FakeRepo:
    size = 100

    def get_pull(self, number):
        if number == 404:
            from github import UnknownObjectException

            raise UnknownObjectException(404)
        return NS(
            number=number, title="Fix total", body="Fixes #4", user=NS(login="dev"),
            html_url=f"https://github.com/acme/shop/pull/{number}", labels=[NS(name="bug")],
            merged_at=datetime(2026, 1, 9, tzinfo=UTC), merge_commit_sha="a" * 40, commits=1,
            get_files=lambda: [NS(filename="cart.py", additions=1, deletions=1, patch=None)],
            get_issue_comments=lambda: [NS(body="Looks good")],
        )  # fmt: skip

    def get_issue(self, number):
        return NS(number=number, title="Total is off", body=None, labels=[], pull_request=None)


class FakeGitHub:
    def get_repo(self, name):
        return FakeRepo()

    def search_issues(self, query):
        self.query = query
        return [NS(number=9)]


async def test_pull_requests_become_our_models():
    client = FakeGitHub()
    source = GitHubSource(client=client)
    found = await source.pull_requests(
        "acme/shop", "dev", date(2026, 1, 1), date(2026, 1, 31), {12, 404}
    )
    assert [p.number for p in found] == [9, 12]  # 404 was asked for but does not exist
    assert found[0].issues[0].title == "Total is off"
    assert found[0].files[0].patch == ""
    assert "author:dev" in client.query and "2026-01-01..2026-01-31" in client.query


async def test_only_the_pull_requests_on_the_time_log_are_read():
    client = FakeGitHub()
    days = (date(2026, 1, 1), date(2026, 1, 31))
    found = await GitHubSource(client=client).pull_requests("acme/shop", "dev", *days, {12})
    assert [p.number for p in found] == [12]
    assert not hasattr(client, "query")  # nothing was missing, so nothing to search for
    found = await GitHubSource(client=client).pull_requests("acme/shop", "dev", *days, set(), True)
    assert [p.number for p in found] == [9]  # a ticket could be in any of them


async def test_a_used_up_limit_says_what_to_do():
    class Limited:
        def get_repo(self, name):
            raise RateLimitExceededException(403)

    days = (date(2026, 1, 1), date(2026, 1, 31))
    with pytest.raises(GitHubDown, match="limit") as error:
        await GitHubSource(client=Limited()).pull_requests("acme/shop", "dev", *days, {12})
    assert "GITHUB_TOKEN" in explain(error.value).next
