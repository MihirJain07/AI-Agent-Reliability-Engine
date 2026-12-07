from dataclasses import asdict
from datetime import UTC, datetime
from statistics import fmean
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.database.connection import Database
from app.database.models import AgentRun, ExecutionStep
from app.reliability.sensitive import redact
from app.tracing.events import Attempt, RunResult, now


def view(row: AgentRun | ExecutionStep) -> dict[str, Any]:
    data = {column.key: getattr(row, column.key) for column in row.__table__.columns}
    for key, value in data.items():
        if isinstance(value, datetime):
            # SQLite returns naive values for UTC timestamps.
            data[key] = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    return data


class TraceStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def start(self, prompt: str, provider: str, scenario: str | None) -> str:
        run_id = str(uuid4())
        with self.db.sessions.begin() as session:
            session.add(AgentRun(id=run_id, prompt=redact(prompt), provider=provider,
                                 scenario=scenario, status="running", started_at=now()))
        return run_id

    def record(self, run_id: str, attempt: Attempt) -> None:
        with self.db.sessions.begin() as session:
            session.merge(ExecutionStep(run_id=run_id, **asdict(attempt)))

    def finish(self, run_id: str, result: RunResult) -> dict:
        with self.db.sessions.begin() as session:
            run = session.get(AgentRun, run_id)
            assert run is not None
            run.finished_at = now()
            for name in ("status", "response", "claims", "error", "latency_ms",
                         "supervisor_calls", "supervisor_llm_calls"):
                setattr(run, name, getattr(result, name))
            return view(run)

    def fail(self, run_id: str, error: str) -> None:
        with self.db.sessions.begin() as session:
            run = session.get(AgentRun, run_id)
            if run:
                run.status, run.error, run.finished_at = "failed", error, now()

    def get(self, run_id: str) -> dict | None:
        with self.db.sessions() as session:
            run = session.get(AgentRun, run_id)
            return view(run) if run else None

    def list_runs(self, limit: int, offset: int) -> list[dict]:
        query = select(AgentRun).order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        with self.db.sessions() as session:
            return [view(row) for row in session.scalars(query.limit(limit).offset(offset))]

    def trace(self, run_id: str) -> list[dict]:
        query = select(ExecutionStep).where(ExecutionStep.run_id == run_id)
        with self.db.sessions() as session:
            return [view(row) for row in session.scalars(query.order_by(ExecutionStep.step, ExecutionStep.attempt))]

    def metrics(self) -> dict:
        with self.db.sessions() as session:
            runs = list(session.scalars(select(AgentRun)))
            steps = list(session.scalars(select(ExecutionStep)))
        retried = {(row.run_id, row.step) for row in steps if row.attempt > 0}
        recovered = {(row.run_id, row.step) for row in steps if row.attempt > 0 and
                     row.outcome in {"answered", "tool_succeeded"}}
        confidence = [row.confidence for row in steps if row.confidence is not None]
        latency = [run.latency_ms for run in runs if run.latency_ms is not None]
        decisions = [row.supervisor["status"] for row in steps if row.supervisor]
        return {
            "total_runs": len(runs),
            "successful_runs": sum(run.status == "succeeded" for run in runs),
            "failed_runs": sum(run.status == "failed" for run in runs),
            "blocked_runs": sum(run.status == "blocked" for run in runs),
            "running_runs": sum(run.status == "running" for run in runs),
            "average_confidence": fmean(confidence) if confidence else None,
            "guardrail_violations": sum(len(row.guardrails) for row in steps),
            "blocked_tool_calls": sum(row.outcome == "blocked" and row.tool is not None for row in steps),
            "retry_success_rate": len(recovered) / len(retried) if retried else None,
            "average_latency_ms": fmean(latency) if latency else None,
            "supervisor_decisions": {key: decisions.count(key) for key in ("approve", "revise", "block")},
        }
