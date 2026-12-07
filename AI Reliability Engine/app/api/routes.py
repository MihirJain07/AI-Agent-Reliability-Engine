from hmac import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from sqlalchemy.exc import SQLAlchemyError

from app.agents.providers import MockProvider
from app.schemas import RunRequest
from app.tracing.replay import replay

router = APIRouter()


def get_run(request: Request, run_id: UUID) -> dict:
    run = request.app.state.store.get(str(run_id))
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


@router.post("/runs", status_code=201)
def start_run(
    payload: RunRequest, request: Request,
    transaction_token: Annotated[str | None, Header(alias="X-Transaction-Token")] = None,
) -> dict:
    state = request.app.state
    settings = state.settings
    if payload.scenario and settings.llm_provider != "mock":
        raise HTTPException(422, "Scripted scenarios require the mock provider")
    provider = MockProvider(payload.scenario) if payload.scenario else state.provider
    configured = settings.transaction_token
    authorized = bool(configured and configured.get_secret_value() and transaction_token and compare_digest(
        transaction_token.encode(), configured.get_secret_value().encode(),
    ))
    run_id = state.store.start(payload.prompt, settings.llm_provider, payload.scenario)
    try:
        result = state.agent.execute(
            payload.prompt, provider, authorized=authorized,
            record=lambda event: state.store.record(run_id, event),
        )
        return state.store.finish(run_id, result)
    except SQLAlchemyError as exc:
        try:
            state.store.fail(run_id, "trace_storage_error")
        except SQLAlchemyError:
            pass
        raise HTTPException(503, "Trace storage unavailable") from exc


@router.get("/runs")
def list_runs(
    request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict]:
    return request.app.state.store.list_runs(limit, offset)


@router.get("/runs/{run_id}")
def run_details(run_id: UUID, request: Request) -> dict:
    return get_run(request, run_id)


@router.get("/runs/{run_id}/trace")
def run_trace(run_id: UUID, request: Request) -> dict:
    run = get_run(request, run_id)
    return {"run_id": run["id"], "events": request.app.state.store.trace(run["id"])}


@router.post("/runs/{run_id}/replay")
def replay_run(run_id: UUID, request: Request) -> dict:
    run = get_run(request, run_id)
    if run["status"] == "running":
        raise HTTPException(409, "Run is still in progress")
    return replay(run, request.app.state.store.trace(run["id"]))


@router.get("/metrics")
def metrics(request: Request) -> dict:
    return request.app.state.store.metrics()


@router.get("/health")
def health(request: Request) -> dict:
    try:
        request.app.state.db.health()
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ok", "database": "reachable"}
