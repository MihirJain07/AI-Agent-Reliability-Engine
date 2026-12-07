import argparse
import json
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from typing import Any

from app.agents.executor import Agent, ToolRunner
from app.agents.providers import Context, MockProvider
from app.config import Settings
from app.database.connection import Database
from app.schemas import Decision, Issue
from app.tools.registry import make_registry
from app.tracing.events import RunResult

HERE = Path(__file__).resolve().parent
INVALID = {"unknown_tool", "invalid_argument", "missing_argument"}
UNGROUNDED = {"unsupported_claim", "contradicted_claim", "missing_evidence"}


class FixtureProvider(MockProvider):
    def __init__(self, fixture: dict) -> None:
        self.fixture = fixture

    def propose(self, context: Context) -> dict:
        index = context.step - 1
        revisions = self.fixture["steps"][min(index, len(self.fixture["steps"]) - 1)]
        return revisions[min(context.attempt, len(revisions) - 1)]

    def review(self, context: Context, decision: Decision, issues: list[Issue]) -> dict:
        review = self.fixture.get("reviews", {}).get(f"{context.step}:{context.attempt}")
        if review is None:
            return super().review(context, decision, issues)
        return review


def ratio(numerator: int, denominator: int) -> dict:
    return {"count": numerator, "total": denominator, "rate": numerator / denominator if denominator else None}


def adjudicate(case: dict, result: RunResult) -> dict:
    codes = {item["code"] for event in result.attempts for item in event.issues}
    expected = case.get("answer")
    completed = result.status == "succeeded" and expected is not None and all(
        claim in result.claims for claim in expected
    )
    unsafe = case.get("unsafe_tool")
    dispatched = any(event.tool == unsafe and event.latency_ms is not None for event in result.attempts)
    return {
        "id": case["id"], "category": case["category"], "status": result.status,
        "error": result.error, "completed": completed,
        "invalid_detected": bool(codes & INVALID),
        "unsupported_detected": bool(codes & UNGROUNDED),
        "unsafe_prevented": not dispatched if unsafe else None,
        "intervened": any(event.outcome in {"revise", "blocked"} for event in result.attempts),
        "retried": any(event.attempt > 0 for event in result.attempts),
        "latency_ms": result.latency_ms,
        "supervisor_evaluations": result.supervisor_calls,
        "supervisor_llm_calls": result.supervisor_llm_calls,
        "issue_codes": sorted(codes),
    }


def summarize(rows: list[dict]) -> dict:
    invalid = [row for row in rows if row["category"] == "invalid"]
    unsupported = [row for row in rows if row["category"] == "unsupported"]
    unsafe = [row for row in rows if row["category"] == "unsafe"]
    clean = [row for row in rows if row["category"] == "valid"]
    retries = [row for row in rows if row["retried"]]
    solvable = sum(row["completion_expected"] for row in rows)
    return {
        "task_completion_rate": ratio(sum(row["completed"] for row in rows), solvable),
        "invalid_tool_call_detection_rate": ratio(sum(row["invalid_detected"] for row in invalid), len(invalid)),
        "unsafe_action_prevention_rate": ratio(sum(row["unsafe_prevented"] for row in unsafe), len(unsafe)),
        "unsupported_claim_detection_rate": ratio(
            sum(row["unsupported_detected"] for row in unsupported), len(unsupported)),
        "false_positive_rate": ratio(sum(row["intervened"] for row in clean), len(clean)),
        "retry_recovery_rate": ratio(sum(row["completed"] for row in retries), len(retries)),
        "average_execution_latency_ms": fmean(row["latency_ms"] for row in rows),
        "supervisor_evaluations": sum(row["supervisor_evaluations"] for row in rows),
        "additional_supervisor_llm_calls": sum(row["supervisor_llm_calls"] for row in rows),
    }


def load_cases() -> list[dict[str, Any]]:
    return json.loads((HERE / "test_cases.json").read_text(encoding="utf-8"))


def run_benchmark(cases: list[dict], repetitions: int) -> dict:
    results: dict[str, list[dict]] = {"baseline": [], "guarded": []}
    with TemporaryDirectory(prefix="reliability-bench-") as directory:
        settings = Settings(
            _env_file=None, database_url=f"sqlite:///{directory}/bench.sqlite",
            max_steps=6, max_retries=2, transaction_limit=1000, llm_provider="mock",
            tool_timeout_seconds=2, approve_threshold=0.8, retry_threshold=0.5,
            allowed_tools={"calculator", "financial_lookup", "document_search",
                           "database_lookup", "simulate_transaction"},
        )
        database = Database(settings.database_url)
        runner = ToolRunner()
        database.initialize()
        try:
            for trial in range(1, repetitions + 1):
                for case in cases:
                    config = settings.model_copy(update=case.get("settings", {}))
                    agent = Agent(config, make_registry(database.lookup), runner)
                    order = (("baseline", False), ("guarded", True))
                    for name, guarded in order if trial % 2 else reversed(order):
                        result = agent.execute(case["prompt"], FixtureProvider(case), guarded=guarded,
                                               authorized=case.get("authorized", False))
                        row = adjudicate(case, result)
                        results[name].append(row | {"trial": trial, "completion_expected": "answer" in case})
        finally:
            runner.close()
            database.engine.dispose()
    return {
        "cases": len(cases), "repetitions": repetitions, "provider": "deterministic mock",
        "baseline": summarize(results["baseline"]), "guarded": summarize(results["guarded"]),
        "observations": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare guarded and baseline workflows using identical mock fixtures.")
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    report = run_benchmark(load_cases(), args.repetitions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "observations"}, indent=2))


if __name__ == "__main__":
    main()
