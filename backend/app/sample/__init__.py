"""The sample case: a made-up shop with a real git repo, so the release check does real work.

Everything here is invented. The app labels it "Sample data" wherever it appears.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from app.core.parse import parse_invoice_csv, parse_timelog_csv
from app.models import Case, ChangedFile, LinkedIssue, PullRequest

HERE = Path(__file__).parent
REPO = "sample/harbor-shop"
CLIENT = "Harbor Shop Inc. (sample)"
VERSION = "1"  # change it when the history below changes, so the repo is rebuilt


@dataclass(frozen=True)
class Commit:
    day: str
    message: str
    files: dict[str, str]
    pull: int | None = None
    body: str = ""
    labels: tuple[str, ...] = ()
    issue: tuple[int, str, str] | None = None
    tag: str | None = None


TAX = "def sales_tax(subtotal, rate):\n    return round(subtotal * rate)\n"
TAX_FIXED = (
    "from decimal import ROUND_HALF_UP, Decimal\n\n\n"
    "def sales_tax(subtotal, rate):\n"
    '    return (subtotal * rate).quantize(Decimal("0.01"), ROUND_HALF_UP)\n'
)
ORDERS = (
    "def confirm(order, mailer):\n"
    '    mailer.send(order.email, "Order confirmed")\n'
    "    order.confirmed = True\n"
)
ORDERS_FIXED = (
    "def confirm(order, mailer):\n"
    "    if order.confirmed:\n"
    "        return\n"
    "    order.confirmed = True\n"
    '    mailer.send(order.email, "Order confirmed")\n'
)
SEARCH = (
    "def search(products, words):\n"
    "    found = []\n"
    "    for product in products:\n"
    "        if all(word in product.text.lower() for word in words):\n"
    "            found.append(product)\n"
    "    return found\n"
)
SEARCH_FAST = (
    "def build_index(products):\n"
    "    index = {}\n"
    "    for product in products:\n"
    "        for word in product.text.lower().split():\n"
    "            index.setdefault(word, set()).add(product)\n"
    "    return index\n\n\n"
    "def search(index, words):\n"
    "    matches = [index.get(word, set()) for word in words]\n"
    "    return set.intersection(*matches) if matches else set()\n"
)
CART = "def first_item(cart):\n    return cart.items[0]\n"
CART_FIXED = "def first_item(cart):\n    return cart.items[0] if cart.items else None\n"
ADDRESS = (
    "def is_valid(address):\n"
    "    return bool(address.street and address.city and address.zip.isdigit())\n"
)
ADDRESS_NEW = (
    "def is_valid(address):\n"
    '    digits = address.zip.replace("-", "")\n'
    "    return bool(address.street and address.city and digits.isdigit())\n\n\n"
    "def save_address(customer, address, label):\n"
    "    customer.addresses[label] = address\n\n\n"
    "def saved_addresses(customer):\n"
    "    return sorted(customer.addresses.items())\n"
)
GIFT = (
    "class GiftCard:\n"
    "    def __init__(self, code, balance):\n"
    "        self.code = code\n"
    "        self.balance = balance\n\n"
    "    def redeem(self, amount):\n"
    "        self.balance -= amount\n"
    "        return amount\n"
)
GIFT_FIXED = GIFT.replace(
    "        self.balance -= amount\n        return amount\n",
    "        used = min(amount, self.balance)\n        self.balance -= used\n        return used\n",
)
EXPORT = (
    "import csv\n\n\n"
    "def export_orders(orders, file):\n"
    "    writer = csv.writer(file)\n"
    '    writer.writerow(["number", "date", "total", "tax"])\n'
    "    for order in orders:\n"
    "        writer.writerow([order.number, order.date, order.total, order.tax])\n"
)

HISTORY = [
    Commit(
        "2026-09-14", "First version of the shop",
        {"shop/tax.py": TAX, "shop/orders.py": ORDERS, "shop/search.py": SEARCH,
         "shop/cart.py": CART, "shop/address.py": ADDRESS},
    ),
    Commit("2026-10-28", "Release 1.4.0", {"VERSION": "1.4.0\n"}, tag="v1.4.0"),
    Commit(
        "2026-11-03", "Add gift cards to checkout", {"shop/gift_cards.py": GIFT}, 41,
        "Customers can now buy a gift card and pay with it at checkout.\n\n"
        "A card has a code and a balance. The balance goes down each time it is used.",
        ("feature",),
    ),
    Commit(
        "2026-11-05", "Fix sales tax rounding on large orders", {"shop/tax.py": TAX_FIXED}, 42,
        "Sales tax was rounded to whole dollars, so large orders were off by up to 50 cents.\n\n"
        "It now rounds to the cent. Nothing else changes.",
        ("bug",),
        (38, "Tax is wrong on big orders",
         "Order 2291 shows $91.00 tax. It should be $90.63. Customers have noticed."),
    ),
    Commit(
        "2026-11-09", "Add CSV export for orders", {"shop/export.py": EXPORT}, 43,
        "The accountant can download all orders for a month as a CSV file.\n\n"
        "Columns: number, date, total and tax.",
        ("feature",),
    ),
    Commit(
        "2026-11-11", "Fix gift card balance going below zero",
        {"shop/gift_cards.py": GIFT_FIXED}, 44,
        "A card could be used for more than its balance. Found while testing before the release.",
        ("bug",),
    ),
    Commit("2026-11-17", "Release 1.5.0", {"VERSION": "1.5.0\n"}, tag="v1.5.0"),
    Commit(
        "2026-11-18", "Fix duplicate order emails", {"shop/orders.py": ORDERS_FIXED}, 45,
        "Refreshing the confirmation page sent the order email again. Each order now sends one.",
        ("bug",),
        (39, "Customers get two emails", "Three customers wrote in about double confirmations."),
    ),
    Commit(
        "2026-11-20", "Fix slow product search", {"shop/search.py": SEARCH_FAST}, 46,
        "Search read every product on every request. It now uses an index, so results come back\n"
        "about 40 times faster on the full catalogue.",
        ("bug",),
    ),
    Commit(
        "2026-11-24", "Fix address form and add saved addresses",
        {"shop/address.py": ADDRESS_NEW}, 47,
        "Nine-digit ZIP codes like 04101-2233 were refused. They now work.\n\n"
        "Customers can also save an address and pick it next time.",
        ("bug", "feature"),
    ),
    Commit(
        "2026-11-25", "Fix crash when the cart is empty", {"shop/cart.py": CART_FIXED}, 48,
        "Opening checkout with an empty cart crashed the page. It now shows the empty cart.",
        ("bug",),
    ),
]  # fmt: skip


def _git(folder: Path, *args: str, day: str = "2026-01-01") -> str:
    when = f"{day}T10:00:00+00:00"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Sample Contractor",
        "GIT_AUTHOR_EMAIL": "sample@example.com",
        "GIT_COMMITTER_NAME": "Sample Contractor",
        "GIT_COMMITTER_EMAIL": "sample@example.com",
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
    }
    done = subprocess.run(
        ["git", *args], cwd=folder, env=env, check=True, capture_output=True, text=True, timeout=30
    )
    return done.stdout.strip("\n")


def _patch(diff: str) -> str:
    return diff[diff.index("@@") :] if "@@" in diff else ""


@dataclass
class SampleSource:
    """Stands in for GitHub for the sample repo only."""

    folder: Path
    pulls: list[PullRequest] = field(default_factory=list)

    @classmethod
    def build(cls, data_dir: Path) -> "SampleSource":
        folder = data_dir / f"sample-repo-{VERSION}"
        fresh = not (folder / "done").exists()
        if fresh:
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            _git(folder, "init", "-q", "-b", "main")
        commits = [] if fresh else _git(folder, "rev-list", "--reverse", "HEAD").split()
        source = cls(folder)
        for number, step in enumerate(HISTORY):
            if fresh:
                for path, content in step.files.items():
                    (folder / path).parent.mkdir(parents=True, exist_ok=True)
                    (folder / path).write_text(content)
                _git(folder, "add", *step.files)
                title = f"{step.message} (#{step.pull})" if step.pull else step.message
                _git(folder, "commit", "-q", "-m", title, day=step.day)
                if step.tag:
                    _git(folder, "tag", step.tag)
                commits.append(_git(folder, "rev-parse", "HEAD"))
            if step.pull:
                source.pulls.append(source._pull(step, commits[number]))
        (folder / "done").touch()
        return source

    def _pull(self, step: Commit, commit: str) -> PullRequest:
        files = []
        for path in step.files:
            diff = _git(self.folder, "diff", f"{commit}~1", commit, "--", path)
            rows = _patch(diff).splitlines()
            files.append(
                ChangedFile(
                    path=path,
                    additions=sum(row.startswith("+") for row in rows),
                    deletions=sum(row.startswith("-") for row in rows),
                    patch="\n".join(rows),
                )
            )
        issue = step.issue
        return PullRequest(
            number=step.pull,
            title=step.message,
            body=step.body,
            author="sample-contractor",
            labels=list(step.labels),
            merged_at=datetime.fromisoformat(f"{step.day}T10:00:00").replace(tzinfo=UTC),
            merge_commit=commit,
            files=files,
            issues=[LinkedIssue(number=issue[0], title=issue[1], body=issue[2])] if issue else [],
        )

    async def pull_requests(self, repo, author, date_from, date_to, numbers, has_tickets=False):
        return self.pulls

    def clone_url(self, repo: str) -> str:
        return str(self.folder)


def invoice_csv() -> str:
    return (HERE / "invoice.csv").read_text()


def timelog_csv() -> str:
    return (HERE / "timelog.csv").read_text()


def sample_case(case_id: str) -> Case:
    invoice = parse_invoice_csv(invoice_csv())
    return Case(
        id=case_id,
        invoice=invoice.model_copy(update={"client": CLIENT, "number": "2026-11"}),
        entries=parse_timelog_csv(timelog_csv()),
        repo=REPO,
        github_username="sample-contractor",
        date_from=date(2026, 11, 1),
        date_to=date(2026, 11, 30),
        work_country="India",
        software_use="own_use",
        release_mode="tags",
    )
