from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
from threading import BoundedSemaphore
from time import perf_counter

from pydantic import ValidationError

from app.agents.providers import Context, Provider, ProviderError
from app.agents.supervisor import review_decision
from app.config import Settings
from app.reliability.confidence import check_evidence, score
from app.reliability.guardrails import inspect, validate_baseline
from app.reliability.self_critique import Feedback, feedback_for
from app.reliability.sensitive import contains_sensitive, json_text, redact
from app.schemas import Decision, Evidence, Issue, StrictModel
from app.tools.registry import Tool
from app.tracing.events import Attempt, RunResult


class ToolBusyError(RuntimeError):
    pass


class ToolRunner:
    def __init__(self, workers: int = 4) -> None:
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent-tool")
        self.slots = BoundedSemaphore(workers)

    def run(self, tool: Tool, args: StrictModel, timeout: float) -> dict:
        if not self.slots.acquire(blocking=False):
            raise ToolBusyError
        try:
            future = self.pool.submit(tool.run, args)
        except RuntimeError:
            self.slots.release()
            raise
        future.add_done_callback(lambda _: self.slots.release())
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            raise

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


@dataclass(frozen=True)
class Agent:
    settings: Settings
    tools: dict[str, Tool]
    runner: ToolRunner

    def execute(
        self, prompt: str, provider: Provider, *, authorized: bool = False,
        record: Callable[[Attempt], None] | None = None, guarded: bool = True,
    ) -> RunResult:
        started = perf_counter()
        events: list[Attempt] = []
        evidence: list[Evidence] = []
        reviews = 0
        available = {name: tool for name, tool in self.tools.items()
                     if not guarded or name in self.settings.allowed_tools}

        def save(event: Attempt, *, new: bool = False) -> None:
            if new:
                events.append(event)
            if record is not None:
                record(event)

        def finish(status: str, error: str | None = None, decision: Decision | None = None) -> RunResult:
            claims = [item.model_dump(mode="json") for item in decision.claims] if decision else []
            response = "\n".join(f"{item['field'].replace('_', ' ')}: {json_text(item['value'])}"
                                 for item in claims) if decision else None
            return RunResult(status, claims, response, error, (perf_counter() - started) * 1000,
                             events, reviews, reviews if provider.remote else 0)

        if contains_sensitive(prompt):
            issue = Issue(code="sensitive_data", kind="verified", message="The request contains sensitive data.")
            event = Attempt(1, 0, outcome="blocked", issues=[issue.model_dump()],
                            guardrails=[issue.model_dump()], confidence=0.0, error=issue.code)
            save(event, new=True)
            return finish("blocked", issue.code)

        for step in range(1, self.settings.max_steps + 1):
            feedback = None
            retries = self.settings.max_retries if guarded else 0
            for attempt in range(retries + 1):
                event = Attempt(step, attempt)
                context = Context(prompt, available, list(evidence), step, attempt, feedback)
                try:
                    raw = provider.propose(context)
                    decision = (Decision.model_validate_json(raw) if isinstance(raw, str)
                                else Decision.model_validate(raw))
                except (ProviderError, ValidationError):
                    issue = Issue(code="invalid_decision", kind="verified",
                                  message="Return a valid tool or final decision matching the schema.")
                    event.issues = [issue.model_dump()]
                    event.error = issue.code
                    event.outcome = "revise" if guarded and attempt < retries else "failed"
                    save(event, new=True)
                    if event.outcome == "failed":
                        return finish("failed", issue.code)
                    feedback = Feedback(None, [issue], issue.message)
                    continue

                event.decision = redact(decision.model_dump(mode="json"))
                event.tool = redact(decision.tool)
                event.arguments = redact(decision.arguments) if decision.tool else None
                parsed = None
                if guarded:
                    inspection = inspect(decision, self.tools, self.settings, authorized)
                    evidence_issues = check_evidence(decision, evidence)
                    verified = inspection.issues + evidence_issues
                    review = None
                    review_error = None
                    if not inspection.blocked:
                        reviews += 1
                        review, review_error = review_decision(provider, context, decision, verified)
                    assessment = score(inspection, evidence_issues, review, self.settings)
                    event.confidence = assessment.value
                    event.components = assessment.components
                    event.supervisor = review.model_dump() if review else None
                    event.guardrails = [item.model_dump() for item in inspection.issues]
                    issues = verified + (review.issues if review else []) + ([review_error] if review_error else [])
                    event.issues = [item.model_dump() for item in issues]
                    if assessment.outcome != "approve":
                        event.error = issues[0].code if issues else "low_confidence"
                        exhausted = assessment.outcome == "revise" and attempt == retries
                        event.outcome = "blocked" if exhausted or assessment.outcome == "block" else "revise"
                        save(event, new=True)
                        if event.outcome == "blocked":
                            return finish("blocked", "retry_limit" if exhausted else event.error)
                        feedback = feedback_for(decision, issues, review)
                        continue
                    parsed = inspection.arguments
                if decision.kind == "final":
                    event.outcome = "answered"
                    save(event, new=True)
                    return finish("succeeded", decision=decision)
                tool = self.tools.get(decision.tool or "")
                if tool is None:
                    event.outcome, event.error = "tool_error", "unknown_tool"
                    save(event, new=True)
                    return finish("failed", event.error)
                if parsed is None:
                    try:
                        parsed = validate_baseline(tool, decision.arguments)
                    except ValidationError:
                        event.outcome, event.error = "tool_error", "tool_schema_error"
                        save(event, new=True)
                        return finish("failed", event.error)

                event.outcome = "executing"
                save(event, new=True)
                tool_started = perf_counter()
                error = None
                try:
                    result = self.runner.run(tool, parsed, self.settings.tool_timeout_seconds)
                    if contains_sensitive(result):
                        event.issues.append(Issue(code="sensitive_output", kind="verified",
                                                  message="A tool returned possible sensitive data.").model_dump())
                        event.guardrails.append(event.issues[-1])
                        error = "sensitive_output"
                    else:
                        item = Evidence(step=step, tool=decision.tool or "", data=result)
                        evidence.append(item)
                        event.response = item.data
                except TimeoutError:
                    error = "tool_timeout"
                except ToolBusyError:
                    error = "tool_busy"
                except (LookupError, ArithmeticError, ValueError):
                    error = "tool_operation_failed"
                except Exception:
                    # Tool exceptions may include secrets. Expose a stable code in the trace.
                    error = "tool_internal_error"
                event.latency_ms = (perf_counter() - tool_started) * 1000
                event.error = error
                event.outcome = "tool_error" if error else "tool_succeeded"
                save(event)
                if error:
                    return finish("failed", error)
                break
        save(Attempt(self.settings.max_steps + 1, 0, outcome="blocked", error="step_limit",
                     guardrails=[Issue(code="step_limit", kind="verified",
                                       message="The workflow reached its step limit.").model_dump()]), new=True)
        return finish("blocked", "step_limit")
