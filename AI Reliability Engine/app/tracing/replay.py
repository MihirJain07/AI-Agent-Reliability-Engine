from typing import Any


def replay(run: dict[str, Any], trace: list[dict[str, Any]]) -> dict:
    """Project saved attempts into an evidence timeline without a provider or tool registry."""
    frames = []
    available = []
    for entry in trace:
        if entry["outcome"] == "tool_succeeded" and entry["response"] is not None:
            available.append(entry["step"])
        frames.append({"event": entry, "available_evidence_steps": list(available)})
    return {
        "run_id": run["id"], "status": run["status"], "error": run["error"],
        "response": run["response"], "claims": run["claims"], "frames": frames,
        "tools_executed": 0, "provider_calls": 0,
    }
