import json

import httpx

from app.agents.executor import Agent, ToolRunner
from app.agents.providers import OpenAIProvider, answer, proposal
from app.config import Settings
from app.tools.registry import make_registry


def test_openai_contract_and_supervisor_call_count():
    requests = []
    responses = iter([
        proposal("calculator", "calculate", operation="add", left=2, right=3),
        {"confidence": 0.95, "status": "approve", "explanation": "Appropriate arithmetic.",
         "correction": "None required."},
        answer(1, result=5),
        {"confidence": 0.95, "status": "approve", "explanation": "Supported answer.",
         "correction": "None required."},
    ])

    def respond(request):
        requests.append(json.loads(request.content))
        assert request.url.path == "/v1/responses"
        body = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(next(responses))},
        ]}]}
        return httpx.Response(200, json=body)

    settings = Settings(_env_file=None, openai_api_key="fixture-key")
    runner = ToolRunner()
    try:
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            agent = Agent(settings, make_registry(lambda _: {}), runner)
            result = agent.execute("Add 2 and 3.", OpenAIProvider(settings, client))
        assert result.status == "succeeded"
        assert result.supervisor_llm_calls == 2
        assert len(requests) == 4
        assert all(request["store"] is False for request in requests)
        assert "fixture-key" not in json.dumps(requests)
        assert json.loads(requests[-1]["input"])["evidence"][0]["data"] == {"result": 5.0}
    finally:
        runner.close()
