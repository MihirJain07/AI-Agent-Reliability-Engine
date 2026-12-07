from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Attempt:
    step: int
    attempt: int
    created_at: datetime = field(default_factory=now)
    decision: dict[str, Any] | None = None
    tool: str | None = None
    arguments: dict[str, Any] | None = None
    response: dict[str, Any] | None = None
    confidence: float | None = None
    components: dict[str, float] | None = None
    supervisor: dict[str, Any] | None = None
    issues: list[dict[str, str]] = field(default_factory=list)
    guardrails: list[dict[str, str]] = field(default_factory=list)
    outcome: str = "proposed"
    error: str | None = None
    latency_ms: float | None = None


@dataclass
class RunResult:
    status: str
    claims: list[dict[str, Any]]
    response: str | None
    error: str | None
    latency_ms: float
    attempts: list[Attempt]
    supervisor_calls: int
    supervisor_llm_calls: int
