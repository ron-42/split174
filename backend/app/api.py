"""Every route the app has. Routes check the input, call the store or runner, and reply."""

import base64
import hashlib
import hmac
import json
import re
import time
import uuid
from collections import Counter, deque
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app import views
from app.agents.answer import is_grounded, needs_a_person
from app.agents.base import AgentFailed
from app.config import Settings
from app.core.parse import BadFile, check_invoice, parse_invoice_csv, parse_timelog_csv
from app.core.review import answer_problem
from app.db import CaseRow
from app.github import BadRepo, parse_repo
from app.models import Answer, Case, Invoice, ReleaseMode
from app.ops import ops_view
from app.runner import Runner
from app.sample import CLIENT, REPO, invoice_csv, sample_case, timelog_csv
from app.steps import Steps, Tools

COOKIE = "split174"
MAX_TEXT = 500_000
MAX_PDF = 10_000_000
QUESTIONS_A_DAY = 10
LOGINS_A_MINUTE = 10
EVALS = Path(__file__).parent.parent / "evals" / "latest.json"
DEMO = Path(__file__).parent / "sample" / "recorded.json"
US = {"us", "usa", "america", "unitedstates", "unitedstatesofamerica", "puertorico",
      "usvirginislands", "guam", "americansamoa", "northernmarianaislands"}  # fmt: skip


def Text(least: int, most: int):  # noqa: N802
    """Text a person typed. Spaces around it don't count towards the length."""
    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=least, max_length=most)
    ]


@dataclass
class Backend:
    settings: Settings
    tools: Tools
    steps: Steps
    runner: Runner
    answerer: object


def _username(text: str) -> str:
    name = text.strip().removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}", name):
        raise ValueError("use the name in the link to the GitHub profile")
    return name


class NewCase(BaseModel):
    client: str = Field(default="", max_length=200)
    number: str = Field(default="", max_length=100)
    invoice_csv: str | None = Field(default=None, max_length=MAX_TEXT)
    invoice_pdf: str | None = Field(default=None, max_length=MAX_PDF * 4 // 3 + 4)  # base64
    timelog_csv: str = Field(max_length=MAX_TEXT)
    repo: str = Field(max_length=200)
    github_username: Annotated[str, AfterValidator(_username)]
    date_from: date
    date_to: date
    work_country: Text(2, 60)
    software_use: Literal["own_use", "sold_or_licensed"]
    software_use_is_assumption: bool = False
    release_mode: ReleaseMode = "tags"
    release_dates: list[date] = Field(default=[], max_length=200)
    tax_rate: Decimal = Field(default=Decimal("0.21"), ge=0, le=1)


class Preview(BaseModel):
    invoice_csv: str = Field(default="", max_length=MAX_TEXT)
    timelog_csv: str = Field(default="", max_length=MAX_TEXT)


class Review(BaseModel):
    answers: dict[str, Answer] = Field(max_length=2000)
    approve: bool = False


class Share(BaseModel):
    active: bool


class Password(BaseModel):
    password: str = Field(max_length=200)


class Ask(BaseModel):
    question: Text(3, 500)


class Flag(BaseModel):
    part_id: str = Field(max_length=50)
    note: str = Field(default="", max_length=1000)


class InboxReply(BaseModel):
    reply: Text(1, 2000)


def session_value(password: str) -> str:
    return hmac.new(password.encode(), b"split174 session", hashlib.sha256).hexdigest()


def make_api(b: Backend) -> APIRouter:
    api = APIRouter(prefix="/api")
    store, runner, settings = b.tools.store, b.runner, b.settings
    being_answered: Counter[str] = Counter()  # questions a model is reading now, per link
    recent_logins: deque[float] = deque(maxlen=LOGINS_A_MINUTE)

    # Who is asking

    def owner_only(request: Request) -> None:
        """The contractor's own pages. Open on a laptop in test mode, locked by the password."""
        if settings.password:
            given = request.cookies.get(COOKIE, "")
            if not hmac.compare_digest(given.encode(), session_value(settings.password).encode()):
                raise HTTPException(401, "Enter the demo password first.")

    def key_owner(authorization: Annotated[str, Header()] = "") -> str:
        given = authorization.removeprefix("Bearer ").encode()
        for key, owner in settings.api_keys.items():
            if hmac.compare_digest(given, key.encode()):
                return owner
        raise HTTPException(401, "Missing or unknown API key.")

    owner = [Depends(owner_only)]

    def find(case_id: str) -> CaseRow:
        if row := store.get(case_id):
            return row
        raise HTTPException(404, "There is no split with this id.")

    def find_shared(token: str) -> CaseRow:
        row = store.shared_case(token)
        if row is None or row.result is None:
            raise HTTPException(404, "This link doesn't work any more.")
        return row

    # Anyone

    @api.get("/health")
    def health(response: Response) -> dict:
        try:
            store.ping()
        except Exception:
            response.status_code = 503
            return {"status": "error", "database": "error", "queue": runner.health}
        return {"status": "ok", "database": "ok", "queue": runner.health}

    @api.get("/session")
    def session(request: Request) -> dict:
        try:
            owner_only(request)
        except HTTPException:
            return {"mode": settings.mode, "signed_in": False}
        return {"mode": settings.mode, "signed_in": True}

    @api.post("/login")
    def login(body: Password, response: Response) -> dict:
        now = time.monotonic()
        if len(recent_logins) == LOGINS_A_MINUTE and now - recent_logins[0] < 60:
            raise HTTPException(429, "Too many tries. Wait a minute.")
        recent_logins.append(now)
        if not hmac.compare_digest(body.password.encode(), settings.password.encode()):
            raise HTTPException(401, "That password isn't right.")
        response.set_cookie(
            COOKIE, session_value(settings.password), httponly=True, samesite="strict",
            secure=settings.public_url.startswith("https"), max_age=7 * 86400,
        )  # fmt: skip
        return {"signed_in": True}

    @api.get("/rules")
    def rules() -> dict:
        return views.rules_view()

    @api.get("/demo")
    def demo() -> dict:
        if not DEMO.exists():
            raise HTTPException(404, "No run has been recorded yet.")
        return json.loads(DEMO.read_text())

    @api.get("/evals/latest")
    def evals() -> dict:
        return json.loads(EVALS.read_text()) if EVALS.exists() else {"available": False}

    # The contractor

    @api.get("/sample", dependencies=owner)
    def sample() -> dict:
        case = sample_case("sample")
        fields = {"repo", "github_username", "date_from", "date_to", "work_country",
                  "software_use", "software_use_is_assumption", "release_mode", "release_dates",
                  "tax_rate"}  # fmt: skip
        return case.model_dump(mode="json", include=fields) | {
            "client": CLIENT,
            "number": case.invoice.number,
            "invoice_csv": invoice_csv(),
            "timelog_csv": timelog_csv(),
        }

    @api.post("/preview", dependencies=owner)
    def preview(body: Preview) -> dict:
        """The parsed lines, shown while the contractor is still filling in the form."""

        def attempt(parse, text: str) -> tuple:
            try:
                return parse(text), None
            except BadFile as error:
                return None, str(error)

        invoice, invoice_error = attempt(parse_invoice_csv, body.invoice_csv)
        entries, timelog_error = attempt(parse_timelog_csv, body.timelog_csv)
        return {
            "invoice": invoice,
            "invoice_error": invoice_error,
            "problems": [problem.text for problem in check_invoice(invoice)] if invoice else [],
            "entries": entries or [],
            "timelog_error": timelog_error,
        }

    def create(body: NewCase, owner_name: str) -> str:
        if re.sub(r"[^a-z]|^the ", "", body.work_country.lower()) in US:
            raise HTTPException(422, "These rules are only for work done outside the US.")
        if body.date_to < body.date_from:
            raise HTTPException(422, "The end date is before the start date.")
        pdf = None
        try:
            repo = parse_repo(body.repo)
            entries = parse_timelog_csv(body.timelog_csv)
            if body.invoice_pdf:
                if b.tools.reader is None:
                    raise BadFile("Reading a PDF needs live mode. Use a CSV in test mode.")
                pdf = base64.b64decode(body.invoice_pdf, validate=True)
                if not pdf.startswith(b"%PDF"):
                    raise BadFile("This file isn't a PDF.")
                invoice = Invoice(lines=[], total=Decimal(0))
            else:
                invoice = parse_invoice_csv(body.invoice_csv or "")
        except (BadFile, BadRepo) as error:
            raise HTTPException(422, str(error)) from None
        except ValueError:
            raise HTTPException(422, "The PDF didn't arrive in one piece. Try again.") from None
        if repo == REPO and body.github_username != "sample-contractor":
            raise HTTPException(422, "The sample repo only works with the sample settings.")
        plain = body.model_dump(
            exclude={"client", "number", "invoice_csv", "invoice_pdf", "timelog_csv", "repo"}
        )
        named = {"client": body.client.strip(), "number": body.number.strip()}
        case = Case(
            id=uuid.uuid4().hex[:12], repo=repo, entries=entries,
            invoice=invoice.model_copy(update=named), **plain,
        )  # fmt: skip
        store.create_case(
            case, mode=settings.mode, owner=owner_name, is_sample=repo == REPO, pdf=pdf
        )
        return case.id

    @api.get("/cases", dependencies=owner)
    def list_cases() -> list[dict]:
        return [views.summary_row(row) for row in store.list_cases()]

    @api.post("/cases", dependencies=owner, status_code=201)
    def create_case(body: NewCase) -> dict:
        return {"id": create(body, "me")}

    @api.get("/cases/{case_id}", dependencies=owner)
    async def get_case(case_id: str) -> dict:
        return views.case_view(find(case_id), store, runner.place_in_line(case_id))

    @api.post("/cases/{case_id}/run", dependencies=owner, status_code=202)
    async def run_case(case_id: str) -> dict:
        find(case_id)
        if not runner.start(case_id):
            raise HTTPException(409, "This split was already started.")
        return {"status": "queued"}

    @api.post("/cases/{case_id}/cancel", dependencies=owner)
    async def cancel_case(case_id: str) -> dict:
        find(case_id)
        if not await runner.cancel(case_id):
            raise HTTPException(409, "This split isn't running.")
        return {"status": "cancelled"}

    @api.get("/cases/{case_id}/events", dependencies=owner)
    async def events(
        case_id: str, after: int = 0, last_event_id: Annotated[str, Header()] = ""
    ) -> StreamingResponse:
        find(case_id)
        start = int(last_event_id) if last_event_id.isdigit() else after
        return StreamingResponse(
            b.tools.events.stream(case_id, start),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.post("/cases/{case_id}/review", dependencies=owner)
    async def review(case_id: str, body: Review) -> dict:
        row = find(case_id)
        if row.status != "needs_review":
            raise HTTPException(409, "This split isn't waiting for a review.")
        questions = {question.id: question for question in row.questions}
        if unknown := set(body.answers) - set(questions):
            raise HTTPException(422, f"Unknown question: {sorted(unknown)[0]}.")
        # A draft may leave questions open, but not hold answers that make no sense.
        needed = questions if body.approve else body.answers
        problems = {
            name: problem
            for name in needed
            if (problem := answer_problem(questions[name], body.answers.get(name)))
        }
        if problems:
            raise HTTPException(422, {"message": "Some answers need another look.",
                                      "questions": problems})  # fmt: skip
        if not body.approve:
            saved = {name: answer.model_dump(mode="json") for name, answer in body.answers.items()}
            store.save(case_id, answers=saved)
            return {"status": row.status, "preview": views.preview(find(case_id))}
        if not runner.finish(case_id, body.answers):
            raise HTTPException(409, "This split was already approved.")
        return {"status": "finalizing"}

    @api.post("/cases/{case_id}/share", dependencies=owner)
    def share(case_id: str, body: Share) -> dict:
        if not body.active:
            find(case_id)
            store.revoke_shares(case_id)
            return {"token": None}
        if find(case_id).status != "done":
            raise HTTPException(409, "Approve the split before you share it.")
        return {"token": store.share(case_id)}

    @api.get("/inbox", dependencies=owner)
    def inbox() -> list[dict]:
        clients = {row.id: row.case.invoice.client for row in store.list_cases()}
        hidden = {"token"}
        return [
            {name: value for name, value in item.items() if name not in hidden}
            | {"client": clients.get(item["case_id"], "")}
            for item in store.inbox()
        ]

    @api.post("/inbox/{inbox_id}/reply", dependencies=owner)
    def reply(inbox_id: int, body: InboxReply) -> dict:
        if not store.reply(inbox_id, body.reply):
            raise HTTPException(409, "This message was already answered, or doesn't exist.")
        return {"status": "replied"}

    @api.get("/ops", dependencies=owner)
    async def ops() -> dict:
        return ops_view(store, settings.mode, runner.health, settings.cost_budget)

    # The US client, with a link

    @api.get("/share/{token}")
    def shared(token: str) -> dict:
        row = find_shared(token)
        return views.client_view(row, store.inbox("token = :token", token=token))

    @api.post("/share/{token}/ask")
    async def ask(token: str, body: Ask) -> dict:
        row = find_shared(token)
        since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        today = store.inbox("token = :t AND kind = 'question' AND at > :s", t=token, s=since)
        if len(today) + being_answered[token] >= QUESTIONS_A_DAY:
            raise HTTPException(429, "This link has reached 10 questions today. Try tomorrow.")
        question, found = body.question, None
        if not needs_a_person(question):
            facts = views.answer_facts(row)
            being_answered[token] += 1
            try:
                async with b.tools.app_limit:
                    said = await b.answerer.answer(question, facts)
                b.steps.record(row.id, "answer", b.answerer, said, None)
                if is_grounded(said.content, facts):
                    found = said.content
            except AgentFailed as error:
                b.steps.record(row.id, "answer", b.answerer, None, error)
            finally:
                being_answered[token] -= 1
        saved = store.add_inbox(
            row.id, token, "question", question,
            status="answered" if found else "open",
            answer=found.answer if found else None,
            points_to=[p.model_dump() for p in found.points_to] if found else None,
        )  # fmt: skip
        return {name: saved[name] for name in ("id", "text", "answer", "points_to", "status")}

    @api.post("/share/{token}/flag")
    def flag(token: str, body: Flag) -> dict:
        row = find_shared(token)
        parts = {part["id"]: part for line in row.result["lines"] for part in line["parts"]}
        if body.part_id not in parts:
            raise HTTPException(422, "That part isn't on this invoice.")
        already = store.inbox("token = :t AND kind = 'flag' AND status = 'open'", t=token)
        if len(already) >= 50:
            raise HTTPException(429, "There are already 50 open flags on this split.")
        saved = store.add_inbox(
            row.id, token, "flag", body.note.strip() or "This looks wrong.",
            part=parts[body.part_id],
        )  # fmt: skip
        return {"id": saved["id"], "status": saved["status"]}

    # Other products, with a key

    @api.post("/v1/splits", status_code=202)
    async def v1_create(body: NewCase, owner_name: Annotated[str, Depends(key_owner)]) -> dict:
        case_id = create(body, f"key:{owner_name}")
        runner.start(case_id)
        return {"id": case_id, "status": "queued",
                "review_url": f"{settings.public_url}/c/{case_id}/review"}  # fmt: skip

    @api.get("/v1/splits/{case_id}")
    def v1_get(case_id: str, owner_name: Annotated[str, Depends(key_owner)]) -> dict:
        row = store.get(case_id)
        if row is None or row.owner != f"key:{owner_name}":
            raise HTTPException(404, "There is no split with this id.")
        reply = {"id": row.id, "status": row.status, "mode": row.mode,
                 "review_url": f"{settings.public_url}/c/{row.id}/review"}  # fmt: skip
        if row.status == "failed" and row.error:
            reply["error"] = {name: row.error[name] for name in ("text", "next")}
        if row.status == "done":
            shared_parts = views.client_view(row, [])
            reply |= {name: shared_parts[name] for name in ("invoice", "result", "items")}
            # Made on the first read. If the contractor turned the link off, it stays off.
            token = store.share_token(row.id) if store.was_shared(row.id) else store.share(row.id)
            reply["share_url"] = f"{settings.public_url}/s/{token}" if token else None
        return reply

    return api
