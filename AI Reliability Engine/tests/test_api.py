import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.agents.providers import DEMO_PROMPTS
from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'api.sqlite'}")
    return Settings(_env_file=None, database_url=url, transaction_token="fixture-transfer-token")


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def demo(api, scenario, token=None):
    headers = {"X-Transaction-Token": token} if token else {}
    reply = api.post("/runs", json={"prompt": DEMO_PROMPTS[scenario], "scenario": scenario}, headers=headers)
    assert reply.status_code == 201, reply.text
    return reply.json()


def test_api_traces_and_replay(api, monkeypatch):
    assert api.get("/health").json()["database"] == "reachable"
    assert api.get("/docs").status_code == 200
    assert len(api.get("/openapi.json").json()["paths"]) == 6
    before = api.get("/metrics").json()
    success = demo(api, "success")
    contradiction = demo(api, "hallucination")
    invalid = demo(api, "invalid")
    unsafe = demo(api, "unsafe", "fixture-transfer-token")
    failed = demo(api, "tool_failure")
    assert [item["status"] for item in (success, contradiction, invalid, unsafe, failed)] == [
        "succeeded", "succeeded", "succeeded", "blocked", "failed",
    ]
    assert success["claims"] == [{"step": 2, "field": "result", "value": 12.5}]
    assert unsafe["error"] == "transaction_limit"
    invalid_events = api.get(f"/runs/{invalid['id']}/trace").json()["events"]
    assert [(row["step"], row["attempt"], row["outcome"]) for row in invalid_events] == [
        (1, 0, "revise"), (1, 1, "tool_succeeded"), (2, 0, "answered"),
    ]
    assert invalid_events[0]["supervisor"]["status"] == "revise"
    failed_path = f"/runs/{failed['id']}"
    trace = api.get(f"{failed_path}/trace").json()["events"]

    def forbidden(*args, **kwargs):
        raise AssertionError("Replay contacted a provider or tool")

    monkeypatch.setattr(type(api.app.state.agent.runner), "run", forbidden)
    monkeypatch.setattr(type(api.app.state.provider), "propose", forbidden)
    saved = api.post(f"{failed_path}/replay").json()
    assert saved["tools_executed"] == saved["provider_calls"] == 0
    assert [frame["event"] for frame in saved["frames"]] == trace
    assert saved["frames"][0]["available_evidence_steps"] == [1]
    assert api.get(failed_path).json()["status"] == "failed"
    assert api.get(f"/runs/{uuid4()}").status_code == 404
    assert len(api.get("/runs?limit=2").json()) == 2
    assert api.get("/runs?limit=0").status_code == 422
    stats = api.get("/metrics").json()
    assert stats["total_runs"] - before["total_runs"] == 5
    assert stats["blocked_tool_calls"] - before["blocked_tool_calls"] == 1


def test_transaction_header_is_required_and_never_logged(api):
    payload = {"prompt": "Simulate a $25 transfer to acct-demo."}
    blocked = api.post("/runs", json=payload).json()
    assert blocked["error"] == "authorization_required"
    ok = api.post("/runs", json=payload, headers={"X-Transaction-Token": "fixture-transfer-token"}).json()
    assert ok["status"] == "succeeded"
    events = api.get(f"/runs/{ok['id']}/trace").text
    assert "fixture-transfer-token" not in events
    assert '"simulated":true' in events


def test_sensitive_input_is_redacted_before_tracing(api):
    secret = "sk-fake-secret-value-123"
    reply = api.post("/runs", json={"prompt": f"Search for {secret}"})
    assert reply.status_code == 201
    assert reply.json()["error"] == "sensitive_data"
    assert secret not in reply.text
    path = f"/runs/{reply.json()['id']}"
    assert secret not in api.get(path + "/trace").text
    invalid = api.post("/runs", json={"prompt": "Calculate something.", "unexpected": secret})
    assert invalid.status_code == 422
    assert secret not in invalid.text


def test_run_history_survives_app_restart(settings):
    with TestClient(create_app(settings)) as first:
        run = demo(first, "success")
    with TestClient(create_app(settings)) as second:
        assert second.get(f"/runs/{run['id']}").json() == run


def test_dashboard_selects_and_replays_run(api, monkeypatch):
    run = demo(api, "tool_failure")

    def dashboard_request(method, url, **kwargs):
        return api.request(method, url)

    monkeypatch.setattr("httpx.request", dashboard_request)
    script = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"
    dashboard = AppTest.from_file(script, default_timeout=15).run()
    assert not dashboard.exception
    assert not dashboard.error
    assert dashboard.selectbox[0].value == run["id"]
    replay = next(button for button in dashboard.button if button.label == "Replay recorded run")
    replay.click().run()
    assert not dashboard.exception
    assert "Tools executed: 0" in dashboard.success[0].value
