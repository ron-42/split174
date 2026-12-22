"""Builds the app: my routes, the runner, and AgentOS for traces."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime

from agno.os import AgentOS
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app import metrics
from app.agents.answer import AnswerAgent, StandInAnswerer
from app.agents.checker import make_checker
from app.agents.classifier import make_classifier
from app.agents.reader import InvoiceReader
from app.agents.standin import StandInAgent, StandInWriter
from app.agents.writer import SummaryWriter
from app.api import Backend, make_api
from app.config import Settings
from app.db import Store, make_db
from app.events import Events
from app.github import GitHubDown, GitHubSource
from app.logs import set_up_logs
from app.runner import Runner
from app.sample import REPO, SampleSource
from app.steps import Steps, Tools
from app.workflow import build_workflow


class DownSource:
    """FAULT=github_down, in test mode only."""

    def clone_url(self, repo: str) -> str:
        return "/nowhere"

    async def pull_requests(self, *args) -> list:
        raise GitHubDown("GitHub did not answer properly (test fault).")


def make_tools(settings: Settings, store: Store) -> tuple[Tools, object]:
    """Real agents in live mode, stand-ins in test mode. Returns the tools and Agent E."""
    github, sample = GitHubSource(settings.github_token), SampleSource.build(settings.data_dir)
    down = DownSource() if settings.fault == "github_down" else None

    def source_for(repo: str):
        return down or (sample if repo == REPO else github)

    shared = dict(store=store, events=Events(store), source_for=source_for, mode=settings.mode)
    if settings.mode == "live":
        token = settings.github_token
        tools = Tools(
            classifier=make_classifier(token), checker=make_checker(token),
            writer=SummaryWriter(), reader=InvoiceReader(), **shared,
        )  # fmt: skip
        return tools, AnswerAgent()
    delay = settings.standin_seconds
    tools = Tools(
        classifier=StandInAgent("classifier", delay, settings.fault),
        checker=StandInAgent("checker", delay, settings.fault),
        writer=StandInWriter(), **shared,
    )  # fmt: skip
    return tools, StandInAnswerer()


def _refresh_inbox_metrics(store: Store) -> None:
    open_items = store.rows("SELECT at FROM inbox WHERE status = 'open' ORDER BY at")
    metrics.INBOX_OPEN.set(len(open_items))
    oldest = datetime.fromisoformat(open_items[0]["at"]) if open_items else None
    metrics.INBOX_OLDEST.set((datetime.now(UTC) - oldest).total_seconds() if oldest else 0)


def create_app(settings: Settings | None = None) -> FastAPI:
    set_up_logs()
    settings = settings or Settings.from_env()
    db = make_db(str(settings.data_dir / "split174.db"))
    store = Store(db.db_engine)
    tools, answerer = make_tools(settings, store)
    steps = Steps(tools)
    workflow = build_workflow(db, steps)
    runner = Runner(workflow, tools)
    metrics.start_at_zero(settings.mode)
    metrics.COST_BUDGET.set(float(settings.cost_budget))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        runner.recover()
        yield
        await runner.stop()

    app = FastAPI(title="Split174", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def explain_bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
        """What is wrong, without sending the input back. It can be huge, or not valid text."""
        problems = [{key: one[key] for key in ("type", "loc", "msg")} for one in error.errors()]
        return JSONResponse({"detail": problems}, status_code=422)

    app.include_router(make_api(Backend(settings, tools, steps, runner, answerer)))

    @app.get("/metrics", include_in_schema=False)
    def prometheus() -> Response:
        _refresh_inbox_metrics(store)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # AgentOS adds its own routes to this app. Caddy keeps them private.
    return AgentOS(
        id="split174",
        workflows=[workflow],
        db=db,
        base_app=app,
        on_route_conflict="preserve_base_app",
        tracing=True,
        telemetry=False,
    ).get_app()
