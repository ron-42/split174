"""One SQLite file: cases, events, cached verdicts, the audit log, share links and the inbox.

Every write is one short transaction. Case states only change through `Store.move`.
"""

import json
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from agno.db.sqlite import SqliteDb
from sqlalchemy import Engine, event, text

from app.core.states import sources_of
from app.models import Answer, Case, CaseStatus, Question, Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY, status TEXT NOT NULL, mode TEXT NOT NULL, owner TEXT NOT NULL,
  is_sample INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL, pdf BLOB,
  run_id TEXT, work TEXT, questions TEXT, answers TEXT, result TEXT, error TEXT,
  work_seconds REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, finished_at TEXT);
CREATE TABLE IF NOT EXISTS events (
  case_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL,
  at TEXT NOT NULL, PRIMARY KEY (case_id, seq));
CREATE TABLE IF NOT EXISTS verdicts (
  key TEXT PRIMARY KEY, verdict TEXT NOT NULL, model TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, at TEXT NOT NULL, mode TEXT NOT NULL,
  step TEXT NOT NULL, agent TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL, input_hash TEXT NOT NULL DEFAULT '', output TEXT NOT NULL DEFAULT '',
  input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens INTEGER NOT NULL DEFAULT 0, cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  seconds REAL NOT NULL DEFAULT 0, cost TEXT);
CREATE INDEX IF NOT EXISTS audit_case ON audit (case_id);
CREATE TABLE IF NOT EXISTS shares (
  token TEXT PRIMARY KEY, case_id TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS inbox (
  id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, token TEXT NOT NULL, kind TEXT NOT NULL,
  part TEXT, text TEXT NOT NULL, answer TEXT, points_to TEXT, status TEXT NOT NULL,
  reply TEXT, at TEXT NOT NULL, replied_at TEXT);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def make_db(db_file: str | None = None) -> SqliteDb:
    """Agno and the app share one file. Agno turns on WAL mode itself."""
    path = Path(db_file or Path(os.environ.get("DATA_DIR", "data")) / "split174.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = SqliteDb(db_file=str(path))

    @event.listens_for(db.db_engine, "connect")
    def wait_for_locks(connection, _):
        connection.execute("PRAGMA busy_timeout = 5000")

    return db


@dataclass
class CaseRow:
    id: str
    status: CaseStatus
    mode: str
    owner: str
    is_sample: bool
    case: Case
    run_id: str | None
    work: dict | None
    questions: list[Question]
    answers: dict[str, Answer]
    result: dict | None
    error: dict | None
    work_seconds: float
    created_at: str
    updated_at: str
    finished_at: str | None


def _to_row(row: Any) -> CaseRow:
    def load(name: str, empty):
        return json.loads(row[name]) if row[name] else empty

    case = Case.model_validate_json(row["data"]).model_copy(update={"status": row["status"]})
    plain = ("id", "status", "mode", "owner", "run_id", "work_seconds")
    return CaseRow(
        **{name: row[name] for name in (*plain, "created_at", "updated_at", "finished_at")},
        is_sample=bool(row["is_sample"]),
        case=case,
        work=load("work", None),
        questions=[Question.model_validate(q) for q in load("questions", [])],
        answers={key: Answer.model_validate(a) for key, a in load("answers", {}).items()},
        result=load("result", None),
        error=load("error", None),
    )


class Store:
    def __init__(self, engine: Engine):
        self._engine = engine
        with engine.begin() as connection:
            for statement in filter(str.strip, SCHEMA.split(";")):
                connection.execute(text(statement))

    def _write(self, sql: str, **values) -> int:
        with self._engine.begin() as connection:
            return connection.execute(text(sql), values).rowcount

    def rows(self, sql: str, **values) -> list[dict]:
        with self._engine.connect() as connection:
            return [dict(row) for row in connection.execute(text(sql), values).mappings()]

    def ping(self) -> None:
        self.rows("SELECT 1")

    # Cases

    def create_case(
        self, case: Case, *, mode: str, owner: str = "me", is_sample: bool = False,
        pdf: bytes | None = None,
    ) -> None:  # fmt: skip
        self._write(
            "INSERT INTO cases (id, status, mode, owner, is_sample, data, pdf, created_at,"
            " updated_at) VALUES (:id, 'draft', :mode, :owner, :sample, :data, :pdf, :at, :at)",
            id=case.id, mode=mode, owner=owner, sample=is_sample,
            data=case.model_dump_json(), pdf=pdf, at=now(),
        )  # fmt: skip

    def get(self, case_id: str) -> CaseRow | None:
        found = self.rows("SELECT * FROM cases WHERE id = :id", id=case_id)
        return _to_row(found[0]) if found else None

    def list_cases(self) -> list[CaseRow]:
        return [_to_row(r) for r in self.rows("SELECT * FROM cases ORDER BY created_at DESC")]

    def pdf(self, case_id: str) -> bytes | None:
        return self.rows("SELECT pdf FROM cases WHERE id = :id", id=case_id)[0]["pdf"]

    def move(self, case_id: str, to: CaseStatus) -> bool:
        """Change state only if the case is in a state that allows it. A double click or a
        second tab finds nothing left to change, so it can never start a second run."""
        allowed = {f"s{n}": state for n, state in enumerate(sources_of(to))}
        finished = now() if to in ("done", "failed", "cancelled") else None
        changed = self._write(
            "UPDATE cases SET status = :to, updated_at = :at, finished_at = :finished"
            f" WHERE id = :id AND status IN ({', '.join(':' + name for name in allowed)})",
            id=case_id, to=to, at=now(), finished=finished, **allowed,
        )  # fmt: skip
        return changed == 1

    def save(self, case_id: str, **columns) -> None:
        known = {"run_id", "work", "questions", "answers", "result", "error", "data"}
        assert set(columns) <= known, columns.keys()
        values = {
            name: value if value is None or isinstance(value, str) else json.dumps(value)
            for name, value in columns.items()
        }
        sets = ", ".join(f"{name} = :{name}" for name in values)
        self._write(
            f"UPDATE cases SET {sets}, updated_at = :at WHERE id = :id",
            id=case_id, at=now(), **values,
        )  # fmt: skip

    def add_seconds(self, case_id: str, seconds: float) -> None:
        self._write(
            "UPDATE cases SET work_seconds = work_seconds + :s WHERE id = :id",
            id=case_id,
            s=seconds,
        )

    def unfinished(self) -> list[str]:
        """Cases a dead server left behind."""
        sql = "SELECT id FROM cases WHERE status IN ('queued', 'running', 'finalizing')"
        return [row["id"] for row in self.rows(sql)]

    # Events

    def add_event(self, case_id: str, kind: str, payload: dict) -> int:
        rows = """INSERT INTO events (case_id, seq, type, payload, at)
                  SELECT :id, COALESCE(MAX(seq), 0) + 1, :type, :payload, :at
                  FROM events WHERE case_id = :id RETURNING seq"""
        with self._engine.begin() as connection:
            values = dict(id=case_id, type=kind, payload=json.dumps(payload), at=now())
            return connection.execute(text(rows), values).scalar_one()

    def events_after(self, case_id: str, seq: int, limit: int = 200) -> list[dict]:
        found = self.rows(
            "SELECT seq, type, payload, at FROM events WHERE case_id = :id AND seq > :seq"
            " ORDER BY seq LIMIT :limit",
            id=case_id, seq=seq, limit=limit,
        )  # fmt: skip
        return [row | {"payload": json.loads(row["payload"])} for row in found]

    # Verdict cache

    def cached_verdict(self, key: str) -> Verdict | None:
        found = self.rows("SELECT verdict FROM verdicts WHERE key = :key", key=key)
        return Verdict.model_validate_json(found[0]["verdict"]) if found else None

    def cache_verdict(self, key: str, verdict: Verdict, model: str) -> None:
        self._write(
            "INSERT OR REPLACE INTO verdicts VALUES (:key, :verdict, :model, :at)",
            key=key, verdict=verdict.model_dump_json(), model=model, at=now(),
        )  # fmt: skip

    # Audit log

    def audit(
        self, case_id: str, *, mode: str, step: str, outcome: str, agent: str = "",
        model: str = "", input_hash: str = "", output: str = "",
        tokens: dict[str, int] | None = None, seconds: float = 0, cost: Decimal | None = None,
    ) -> None:  # fmt: skip
        counts = dict.fromkeys(("input", "output", "cache_read", "cache_write"), 0) | (tokens or {})
        self._write(
            "INSERT INTO audit (case_id, at, mode, step, agent, model, outcome, input_hash, output,"
            " input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, seconds, cost)"
            " VALUES (:case_id, :at, :mode, :step, :agent, :model, :outcome, :hash, :output,"
            " :input, :output_tokens, :cache_read, :cache_write, :seconds, :cost)",
            case_id=case_id, at=now(), mode=mode, step=step, agent=agent, model=model,
            outcome=outcome, hash=input_hash, output=output, input=counts["input"],
            output_tokens=counts["output"], cache_read=counts["cache_read"],
            cache_write=counts["cache_write"], seconds=seconds,
            cost=None if cost is None else str(cost),
        )  # fmt: skip

    def case_cost(self, case_id: str) -> Decimal:
        found = self.rows("SELECT cost FROM audit WHERE case_id = :id AND cost != ''", id=case_id)
        return sum((Decimal(row["cost"]) for row in found), Decimal(0))

    # Share links

    def share(self, case_id: str) -> str:
        """The live link for a case, made once and reused until it is revoked."""
        if token := self.share_token(case_id):
            return token
        token = secrets.token_urlsafe(32)
        self._write(
            "INSERT INTO shares VALUES (:token, :id, :at, NULL)", token=token, id=case_id, at=now()
        )
        return token

    def was_shared(self, case_id: str) -> bool:
        return bool(self.rows("SELECT 1 FROM shares WHERE case_id = :id", id=case_id))

    def share_token(self, case_id: str) -> str | None:
        found = self.rows(
            "SELECT token FROM shares WHERE case_id = :id AND revoked_at IS NULL", id=case_id
        )
        return found[0]["token"] if found else None

    def revoke_shares(self, case_id: str) -> None:
        self._write(
            "UPDATE shares SET revoked_at = :at WHERE case_id = :id AND revoked_at IS NULL",
            id=case_id, at=now(),
        )  # fmt: skip

    def shared_case(self, token: str) -> CaseRow | None:
        found = self.rows(
            "SELECT case_id FROM shares WHERE token = :token AND revoked_at IS NULL", token=token
        )
        return self.get(found[0]["case_id"]) if found else None

    # Inbox

    def add_inbox(self, case_id: str, token: str, kind: str, message: str, **more) -> dict:
        values = dict.fromkeys(("part", "answer", "points_to")) | {"status": "open"} | more
        for name in ("part", "points_to"):
            values[name] = json.dumps(values[name]) if values[name] else None
        with self._engine.begin() as connection:
            new_id = connection.execute(
                text(
                    "INSERT INTO inbox (case_id, token, kind, part, text, answer, points_to,"
                    " status, at) VALUES (:case_id, :token, :kind, :part, :text, :answer,"
                    " :points_to, :status, :at) RETURNING id"
                ),
                dict(case_id=case_id, token=token, kind=kind, text=message, at=now(), **values),
            ).scalar_one()
        return self.inbox("id = :id", id=new_id)[0]

    def inbox(self, where: str = "1 = 1", **values) -> list[dict]:
        found = self.rows(f"SELECT * FROM inbox WHERE {where} ORDER BY id DESC", **values)
        return [
            row | {name: json.loads(row[name]) if row[name] else None
                   for name in ("part", "points_to")}
            for row in found
        ]  # fmt: skip

    def reply(self, inbox_id: int, reply: str) -> bool:
        return self._write(
            "UPDATE inbox SET reply = :reply, status = 'replied', replied_at = :at"
            " WHERE id = :id AND status = 'open'",
            id=inbox_id, reply=reply, at=now(),
        ) == 1  # fmt: skip
