from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.agents.executor import Agent, ToolRunner
from app.agents.providers import MockProvider, OpenAIProvider
from app.api.routes import router
from app.config import Settings
from app.database.connection import Database
from app.tools.registry import make_registry
from app.tracing.logger import TraceStore


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        db = Database(config.database_url, config.tool_timeout_seconds)
        runner = ToolRunner()
        try:
            db.initialize()
            with httpx.Client(timeout=20.0) as client:
                state = application.state
                state.settings = config
                state.db = db
                state.store = TraceStore(db)
                state.agent = Agent(config, make_registry(db.lookup), runner)
                state.provider = (OpenAIProvider(config, client) if config.llm_provider == "openai"
                                  else MockProvider())
                yield
        finally:
            runner.close()
            db.engine.dispose()

    application = FastAPI(title="AI Agent Reliability Engine", version="1.0.0", lifespan=lifespan)

    @application.exception_handler(SQLAlchemyError)
    async def database_error(_: Request, __: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    @application.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"type": error["type"], "msg": error["msg"]} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    application.include_router(router)
    return application


app = create_app()
