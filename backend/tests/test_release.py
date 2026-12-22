"""Was the code a fix changed already released? Tested on real git repos."""

import asyncio
from datetime import date

import pytest

from app.core.release import is_release_tag, parse_hunks
from app.gitrepo import CloneTooLarge, GitError, check_release, cloned
from app.models import ChangedFile, PullRequest
from tests.repo_factory import Repo

CART = "def total(items):\n    return sum(items) + 1\n"
CART_FIXED = "def total(items):\n    return sum(items)\n"


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "origin")


def pr(commit: str, *paths: str, commits: int = 1) -> PullRequest:
    return PullRequest(
        number=7,
        title="Fix cart total",
        merge_commit=commit,
        commit_count=commits,
        files=[ChangedFile(path=path) for path in paths],
    )


async def check(repo: Repo, pull: PullRequest, mode="tags", dates=()):
    async with cloned(str(repo.path)) as clone:
        return await check_release(clone, pull, mode, list(dates))


async def test_a_bug_that_shipped_is_released(repo):
    bug = repo.commit("Add cart", cart_py=CART)
    repo.tag("v1.0.0")
    fix = repo.commit("Fix total", cart_py=CART_FIXED)
    result = await check(repo, pr(fix, "cart.py"))
    assert result.state == "released"
    assert [(p.commit, p.released_in) for p in result.proof] == [(bug, ["v1.0.0"])]


async def test_a_bug_fixed_before_the_first_release(repo):
    repo.commit("Add cart", cart_py=CART)
    fix = repo.commit("Fix total", cart_py=CART_FIXED)
    repo.tag("v1.0.0")  # comes after the fix, so it proves nothing about the bug
    assert (await check(repo, pr(fix, "cart.py"))).state == "not_released"


async def test_an_unreleased_feature_in_a_live_product(repo):
    repo.commit("Add shop", shop_py="open = True\n")
    repo.tag("v1.0.0")
    repo.commit("Add cart", cart_py=CART)
    fix = repo.commit("Fix total", cart_py=CART_FIXED)
    assert (await check(repo, pr(fix, "cart.py"))).state == "not_released"


async def test_a_fix_touching_old_and_new_code_is_mixed(repo):
    repo.commit("Add shop", shop_py="open = 1\n")
    repo.tag("v1.0.0")
    repo.commit("Add cart", cart_py=CART)
    fix = repo.commit("Fix both", cart_py=CART_FIXED, shop_py="open = True\n")
    assert (await check(repo, pr(fix, "cart.py", "shop.py"))).state == "mixed"


async def test_a_release_candidate_is_not_a_release(repo):
    repo.commit("Add cart", cart_py=CART)
    repo.tag("v1.0.0-rc.1")
    fix = repo.commit("Fix total", cart_py=CART_FIXED)
    result = await check(repo, pr(fix, "cart.py"))
    assert result.state == "unknown"  # no release tags at all, so tags can't answer it
    assert "no release tags" in result.reason


async def test_a_fix_that_only_adds_lines_looks_at_the_code_around_it(repo):
    repo.commit("Add cart", cart_py="def total(items):\n    return sum(items)\n")
    repo.tag("v1.0.0")
    guarded = "def total(items):\n    items = items or []\n    return sum(items)\n"
    fix = repo.commit("Guard against None", cart_py=guarded)
    assert (await check(repo, pr(fix, "cart.py"))).state == "released"


async def test_tests_and_docs_do_not_count_as_the_broken_code(repo):
    repo.commit("Add docs", README_md="old\n", tests__test_a_py="assert 1\n")
    repo.tag("v1.0.0")
    repo.commit("Add cart", cart_py=CART)
    fix = repo.commit("Fix", cart_py=CART_FIXED, README_md="new\n", tests__test_a_py="assert 2\n")
    pull = pr(fix, "cart.py", "README.md", "tests/test_a.py")
    assert (await check(repo, pull)).state == "not_released"


async def test_only_new_files_is_unknown(repo):
    repo.commit("Add shop", shop_py="open = True\n")
    repo.tag("v1.0.0")
    fix = repo.commit("Add cart", cart_py=CART)
    assert (await check(repo, pr(fix, "cart.py"))).state == "unknown"


async def test_a_merge_commit_is_compared_with_the_branch_it_joined(repo):
    repo.commit("Add cart", cart_py=CART)
    repo.tag("v1.0.0")
    repo.git("checkout", "-q", "-b", "fix")
    repo.commit("Fix total", cart_py=CART_FIXED)
    repo.git("checkout", "-q", "main")
    repo.commit("Unrelated", shop_py="open = True\n")
    repo.day += 1
    repo.git("merge", "-q", "--no-ff", "fix", "-m", "Merge fix")
    merge = repo.git("rev-parse", "HEAD")
    assert (await check(repo, pr(merge, "cart.py"))).state == "released"


async def test_a_rebase_merge_looks_at_every_commit(repo):
    repo.commit("Add shop", shop_py="open = 1\n", cart_py=CART)
    repo.tag("v1.0.0")
    repo.commit("Fix total", cart_py=CART_FIXED)
    last = repo.commit("Fix flag", shop_py="open = True\n")
    result = await check(repo, pr(last, "cart.py", "shop.py", commits=2))
    assert result.state == "released"
    assert len(result.proof) == 1


async def test_deploy_on_merge_means_merged_code_was_live(repo):
    repo.commit("Add cart", cart_py=CART)
    fix = repo.commit("Fix total", cart_py=CART_FIXED)
    assert (await check(repo, pr(fix, "cart.py"), "deploy_on_merge")).state == "released"
    # Going live later than the fix means the bug never reached a user.
    late = await check(repo, pr(fix, "cart.py"), "deploy_on_merge", [date(2026, 2, 1)])
    assert late.state == "not_released"


async def test_manual_release_dates(repo):
    repo.commit("Add cart", cart_py=CART)  # 2 January
    repo.day += 5
    fix = repo.commit("Fix total", cart_py=CART_FIXED)  # 8 January
    pull = pr(fix, "cart.py")
    assert (await check(repo, pull, "manual_dates", [date(2026, 1, 4)])).state == "released"
    assert (await check(repo, pull, "manual_dates", [date(2026, 1, 9)])).state == "not_released"
    assert (await check(repo, pull, "manual_dates", [])).state == "unknown"


async def test_a_commit_we_cannot_find_is_unknown_not_a_crash(repo):
    repo.commit("Add cart", cart_py=CART)
    assert (await check(repo, pr("f" * 40, "cart.py"))).state == "unknown"
    assert (await check(repo, pr("--output=/tmp/x", "cart.py"))).state == "unknown"


async def test_the_clone_has_no_working_files_and_is_removed(repo):
    repo.commit("Add cart", cart_py=CART)
    async with cloned(str(repo.path)) as clone:
        assert not (clone / "cart.py").exists()
    assert not clone.exists()


async def test_a_repo_over_the_size_limit_is_refused(repo):
    import random

    noise = random.Random(1).randbytes(3_000_000).hex()
    repo.commit("Add blob", blob_py=noise)
    with pytest.raises(CloneTooLarge):
        async with cloned("file://" + str(repo.path), max_mb=1):
            pass


async def test_a_missing_repo_fails_with_a_plain_error(tmp_path):
    with pytest.raises(GitError):
        async with cloned(str(tmp_path / "nowhere")):
            pass


async def test_git_never_blocks_the_event_loop(repo):
    repo.commit("Add cart", cart_py=CART)
    ticks = 0

    async def tick():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.001)

    ticker = asyncio.create_task(tick())
    async with cloned(str(repo.path)):
        pass
    ticker.cancel()
    assert ticks > 3


def test_release_tag_names():
    yes = ["v1.0.0", "1.2", "release-3.4.1", "pkg@2.0.1", "v2026.01.15"]
    no = ["v1.0.0-rc.1", "2.0.0-beta2", "1.0.0.dev3", "nightly-2026-01-01", "latest", "v2-alpha"]
    assert all(map(is_release_tag, yes))
    assert not any(map(is_release_tag, no))


def test_hunks_give_the_old_line_ranges():
    diff = (
        "--- a/src/a.py\n+++ b/src/a.py\n@@ -3,2 +3 @@ def f():\n-x\n-y\n+z\n"
        "@@ -9,0 +9,2 @@\n+n\n+m\n--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+q\n"
    )
    hunks = parse_hunks(diff)
    assert hunks["src/a.py"].changed == [(3, 2)]
    assert hunks["src/a.py"].added_after == [9]
    assert "new.py" not in hunks
