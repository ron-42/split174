"""Shapes what is stored into what a screen needs. Nothing is calculated here."""

from app.core.allocate import bucket_totals
from app.core.quotes import locate
from app.core.review import allocate_invoice
from app.db import CaseRow, Store
from app.models import Evidence, WorkItem
from app.rules import NOTICE_URL, RULES
from app.steps import work_from

BUCKET_NAMES = {
    "new_software": "new software",
    "maintenance": "maintenance",
    "other": "other work",
    "unclear": "needs review",
    "needs_review": "needs review",
    "us_work": "work inside the US",
}


def rules_view() -> dict:
    return {
        "notice_url": NOTICE_URL,
        "rules": [
            {"id": r.id, "text": r.text, "bucket": r.bucket, "source": r.source, "note": r.note}
            for r in RULES.values()
        ],
    }


def summary_row(row: CaseRow) -> dict:
    totals = row.result["totals"] if row.result else None
    return {
        "id": row.id,
        "status": row.status,
        "mode": row.mode,
        "is_sample": row.is_sample,
        "client": row.case.invoice.client or "Unnamed client",
        "number": row.case.invoice.number,
        "amount": str(row.case.invoice.total),
        "totals": totals,
        "updated_at": row.updated_at,
    }


def _verdict_view(verdict: dict | None, item: WorkItem) -> dict | None:
    if verdict is None:
        return None
    evidence = [locate(Evidence.model_validate(e), item) for e in verdict["evidence"]]
    return verdict | {"evidence": evidence}


def item_views(row: CaseRow) -> list[dict]:
    if not row.work:
        return []
    views = []
    for item_id, data in row.work["items"].items():
        item, decision = WorkItem.model_validate(data), row.work["decisions"][item_id]
        picked = row.answers.get(f"bucket:{item_id}")
        by_contractor = picked is not None and picked.choice != "needs_review"
        views.append(
            {
                "id": item_id,
                "kind": item.kind,
                "title": item.title,
                "body": item.body,
                "url": item.url,
                "bucket": picked.choice if by_contractor else decision["bucket"],
                "decided_by": "contractor" if by_contractor else decision["decided_by"],
                "reason": decision["reason"],
                "rule_id": None if by_contractor else decision["rule_id"],
                "disagreed": decision["disagreed"],
                "mixed": decision["mixed"],
                "release": data["release"],
                "statement_only": item.kind == "time_entry",
                "classifier": _verdict_view(row.work["first"].get(item_id), item),
                "checker": _verdict_view(row.work["second"].get(item_id), item),
            }
        )
    return views


def _shared_parts(row: CaseRow) -> dict:
    case = row.case
    return summary_row(row) | {
        "period": [str(case.date_from), str(case.date_to)],
        "repo": case.repo,
        "work_country": case.work_country,
        "invoice": case.invoice.model_dump(mode="json"),
        "entries": [entry.model_dump(mode="json") for entry in case.entries],
        "items": item_views(row),
        "result": {k: v for k, v in row.result.items() if k != "facts"} if row.result else None,
    }


def preview(row: CaseRow) -> dict[str, str] | None:
    """What the split would be with the answers so far, so nobody approves it unseen."""
    if row.status != "needs_review":
        return None
    parts = allocate_invoice(work_from(row.case, row.work), row.answers)
    return {bucket: str(amount) for bucket, amount in bucket_totals(parts).items()}


def case_view(row: CaseRow, store: Store, place_in_line: int | None) -> dict:
    """Everything the contractor may see."""
    return _shared_parts(row) | {
        "error": row.error,
        "place_in_line": place_in_line,
        "questions": [question.model_dump(mode="json") for question in row.questions],
        "answers": {key: a.model_dump(mode="json") for key, a in row.answers.items()},
        "preview": preview(row),
        "cost": str(store.case_cost(row.id)),
        "seconds": round(row.work_seconds, 1),
        "share_token": store.share_token(row.id),
        "settings": row.case.model_dump(
            mode="json",
            include={
                "github_username",
                "software_use",
                "software_use_is_assumption",
                "release_mode",
                "release_dates",
                "tax_rate",
            },
        ),  # fmt: skip
    }


def client_view(row: CaseRow, messages: list[dict]) -> dict:
    """What the US client sees: the result and its proof, without cost or internal errors."""
    keep = ("id", "kind", "text", "answer", "points_to", "part", "status", "reply", "at")
    return _shared_parts(row) | {
        "messages": [{name: message[name] for name in keep} for message in messages]
    }


def answer_facts(row: CaseRow) -> dict:
    """The only thing Agent E knows: this one case."""
    facts = row.result["facts"]
    return facts | {
        "lines": [
            {name: line[name] for name in ("id", "description", "hours", "rate", "amount")}
            | {"parts": [
                {"bucket": BUCKET_NAMES[p["bucket"]], "hours": p["hours"], "amount": p["amount"],
                 "items": p["item_ids"]}
                for p in line["parts"]
            ]}
            for line in row.result["lines"]
        ],
        "items": [
            {
                "id": item["id"],
                "title": item["title"],
                "bucket_name": BUCKET_NAMES[item["bucket"]],
                "rule_id": item["rule_id"],
                "reason": item["reason"],
                "decided_by": item["decided_by"],
                "release": (item["release"] or {}).get("reason"),
                "code_it_changed_shipped_in": sorted(
                    {tag for proof in (item["release"] or {}).get("proof", [])
                     for tag in proof["released_in"]}
                ),
            }
            for item in item_views(row)
        ],
    }  # fmt: skip
