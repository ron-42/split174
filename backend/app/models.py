"""The data the app works with. Money and hours are always Decimal, never float."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field


def _no_floats(value):
    if isinstance(value, float):
        raise ValueError("use a string or Decimal, not a float")
    return value


Number = Annotated[Decimal, BeforeValidator(_no_floats)]

VerdictBucket = Literal["new_software", "maintenance", "other", "unclear"]
# Where money can end up. "us_work" follows different rules and is left out of the calculation.
MoneyBucket = Literal["new_software", "maintenance", "other", "needs_review", "us_work"]
CaseStatus = Literal[
    "draft",
    "queued",
    "running",
    "needs_review",
    "finalizing",
    "done",
    "failed",
    "cancelled",
    "interrupted",
]
ReleaseMode = Literal["tags", "deploy_on_merge", "manual_dates"]
ReleaseState = Literal["released", "not_released", "mixed", "unknown"]


class InvoiceLine(BaseModel):
    id: str
    description: str
    hours: Number | None
    rate: Number | None
    amount: Number
    source_text: str


class Invoice(BaseModel):
    number: str = ""
    client: str = ""
    lines: list[InvoiceLine]
    total: Number


class TimeEntry(BaseModel):
    id: str
    date: date
    hours: Number
    description: str
    refs: list[str] = []
    worked_in_us: bool = False
    line_id: str | None = None


class ChangedFile(BaseModel):
    path: str
    additions: int = 0
    deletions: int = 0
    patch: str = ""


class LinkedIssue(BaseModel):
    number: int
    title: str
    body: str = ""
    labels: list[str] = []


class PullRequest(BaseModel):
    number: int
    title: str
    body: str = ""
    author: str = ""
    url: str = ""
    labels: list[str] = []
    merged_at: datetime | None = None
    merge_commit: str | None = None
    commit_count: int = 1
    files: list[ChangedFile] = []
    issues: list[LinkedIssue] = []
    comments: list[str] = []


class IntroducedBy(BaseModel):
    """A commit that wrote code the fix changed, and the releases that shipped it."""

    commit: str
    date: datetime
    released_in: list[str] = []


class ReleaseCheck(BaseModel):
    state: ReleaseState
    reason: str
    proof: list[IntroducedBy] = []


class WorkItem(BaseModel):
    id: str
    kind: Literal["pr", "time_entry"]
    title: str
    body: str = ""
    url: str = ""
    labels: list[str] = []
    files: list[ChangedFile] = []
    issues: list[LinkedIssue] = []
    comments: list[str] = []
    release: ReleaseCheck | None = None


class Evidence(BaseModel):
    source: Literal["title", "body", "diff", "issue", "time_entry"]
    quote: str


class Verdict(BaseModel):
    item_id: str
    bucket: VerdictBucket
    rule_id: str
    reason: str
    evidence: list[Evidence]
    confidence: Literal["high", "medium", "low"]
    question: str | None = None
    mixed: bool = False  # a fix and a feature in one, so the hours need splitting


class Choice(BaseModel):
    id: str
    label: str


class SplitPart(BaseModel):
    """One box to type hours into: an item, or one side of a mixed pull request."""

    id: str
    label: str


class Question(BaseModel):
    id: str
    kind: Literal["bucket", "hours_split", "invoice", "line_bucket", "entry_line"]
    item_id: str
    text: str
    choices: list[Choice]
    hours: Number | None = None
    parts: list[SplitPart] = []


class Answer(BaseModel):
    choice: str
    hours: dict[str, Number] = {}


class Allocation(BaseModel):
    """One part of one invoice line. A time entry can cover several pull requests."""

    line_id: str
    entry_id: str | None
    item_ids: list[str]
    bucket: MoneyBucket
    hours: Number | None
    amount: Number


class Case(BaseModel):
    id: str
    invoice: Invoice
    entries: list[TimeEntry] = []
    repo: str
    github_username: str
    date_from: date
    date_to: date
    work_country: str
    software_use: Literal["own_use", "sold_or_licensed"]
    software_use_is_assumption: bool = False
    release_mode: ReleaseMode = "tags"
    release_dates: list[date] = []
    tax_rate: Number = Field(default=Decimal("0.21"), ge=0, le=1)
    status: CaseStatus = "draft"


class AuditEvent(BaseModel):
    time: datetime
    step: str
    input_hash: str
    output: str
    model: str = ""
    tokens: int = 0
    cost: Number = Decimal(0)
