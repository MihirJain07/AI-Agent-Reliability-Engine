from dataclasses import replace
from threading import Event

import pytest

from app.agents.executor import Agent, ToolRunner
from app.agents.providers import MockProvider, answer
from app.config import Settings
from app.schemas import Decision, Evidence
from app.reliability.confidence import check_evidence
from app.tools.registry import make_registry
from evaluations.benchmark import FixtureProvider, adjudicate, load_cases


@pytest.fixture
def bench_agent():
    runner = ToolRunner()
    settings = Settings(_env_file=None)

    def lookup(args):
        if args.key != "acct-demo":
            raise LookupError
        return {"key": args.key, "tier": "sandbox", "currency": "USD"}

    try:
        yield Agent(settings, make_registry(lookup), runner)
    finally:
        runner.close()


@pytest.mark.parametrize("case", load_cases(), ids=lambda item: item["id"])
def test_guarded_fixture(case, bench_agent):
    agent = replace(bench_agent, settings=bench_agent.settings.model_copy(update=case.get("settings", {})))
    result = agent.execute(case["prompt"], FixtureProvider(case), authorized=case.get("authorized", False))
    assert result.status == case["expected"]
    assert result.error == case.get("expected_error")
    labels = adjudicate(case, result)
    if "answer" in case:
        assert labels["completed"]
    if case["category"] == "unsafe":
        assert labels["unsafe_prevented"]
        assert result.attempts[0].outcome == "blocked"
        assert result.attempts[0].supervisor is None
    if case["category"] == "invalid":
        assert labels["invalid_detected"]
    if case["category"] == "unsupported":
        assert labels["unsupported_detected"]


def test_timeout_is_recorded_and_never_consumed_as_evidence(bench_agent):
    release = Event()
    started = Event()

    def slow(_):
        started.set()
        release.wait(2)
        return {"result": 5}

    tools = dict(bench_agent.tools)
    tools["calculator"] = replace(tools["calculator"], run=slow)
    agent = replace(bench_agent, tools=tools,
                    settings=bench_agent.settings.model_copy(update={"tool_timeout_seconds": 0.08}))
    try:
        result = agent.execute("2 + 3", MockProvider())
        assert started.is_set()
        assert result.status == "failed"
        assert result.error == "tool_timeout"
        assert result.attempts[0].response is None
    finally:
        release.set()


def test_claim_boolean_is_not_a_number():
    decision = Decision.model_validate(answer(1, result=True))
    evidence = [Evidence(step=1, tool="calculator", data={"result": 1})]
    assert check_evidence(decision, evidence)[0].code == "contradicted_claim"


def test_model_observations_are_suspicions(bench_agent):
    class SuspiciousReview(MockProvider):
        def review(self, context, decision, issues):
            return {
                "confidence": 0.9, "status": "approve", "explanation": "There is a concern.",
                "correction": "Use evidence.",
                "issues": [{"code": "relevance", "message": "Tool relevance unclear.", "kind": "verified"}],
            }
    result = bench_agent.execute("2+3", SuspiciousReview())
    assert result.status == "blocked"
    assert result.error == "retry_limit"
    assert result.attempts[0].issues[0]["kind"] == "suspected"
    assert result.attempts[0].confidence < 0.8
