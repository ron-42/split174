"""Which changed files say something about the work, and which are noise."""

import re

_LOCKFILES = {
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
    "bun.lockb", "poetry.lock", "pdm.lock", "uv.lock", "pipfile.lock", "cargo.lock", "go.sum",
    "gemfile.lock", "composer.lock", "mix.lock", "packages.lock.json", "flake.lock",
}  # fmt: skip
_GENERATED = re.compile(
    r"(^|/)(vendor|third_party|node_modules|dist|build|generated|__generated__|__snapshots__)/"
    r"|\.min\.(js|css)$|\.map$|\.pb\.go$|_pb2(_grpc)?\.py$|\.snap$|\.g\.dart$|\.designer\.cs$",
    re.I,
)
_TESTS = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|testdata|fixtures)/"
    r"|(^|/)(test_[^/]*|conftest)\.py$|[._-](test|spec)\.[a-z]+$|_test\.(py|go|rb)$",
    re.I,
)
_DOCS = re.compile(r"(^|/)docs?/|\.(md|mdx|rst|txt|adoc)$|(^|/)(changes|changelog)[^/]*$", re.I)


def is_noise(path: str) -> bool:
    """Lockfiles, generated and vendored files. Nobody wrote these by hand."""
    return path.rsplit("/", 1)[-1].lower() in _LOCKFILES or bool(_GENERATED.search(path))


def is_product_code(path: str) -> bool:
    """Code a user could have run. Fixing a test doesn't fix the released product."""
    return not (is_noise(path) or _TESTS.search(path) or _DOCS.search(path))
