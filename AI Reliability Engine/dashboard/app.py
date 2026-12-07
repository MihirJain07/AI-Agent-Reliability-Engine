import os
from typing import Any

import httpx
import streamlit as st

API = os.getenv("RELIABILITY_API_URL", "http://127.0.0.1:8000").rstrip("/")


def fetch(path: str, method: str = "GET") -> Any:
    response = httpx.request(method, f"{API}{path}", timeout=5)
    response.raise_for_status()
    return response.json()


def number(value: float | None, template: str) -> str:
    return template.format(value) if value is not None else "—"


def render_event(event: dict) -> None:
    confidence = number(event["confidence"], "{:.2f}")
    title = (f"Step {event['step']} · Attempt {event['attempt'] + 1} · "
             f"{event['tool'] or 'Decision'} · {event['outcome'].replace('_', ' ')}")
    with st.expander(title):
        st.caption(f"Confidence {confidence} · Tool time {number(event['latency_ms'], '{:.1f} ms')}")
        if event["error"]:
            st.text(event["error"])
        for label, key in (
            ("Proposal", "decision"), ("Tool response", "response"),
            ("Confidence components", "components"), ("Supervisor", "supervisor"),
            ("Guardrail findings", "guardrails"), ("Detected issues", "issues"),
        ):
            if event.get(key):
                st.markdown(f"**{label}**")
                st.json(event[key])


def main() -> None:
    st.set_page_config(page_title="Agent Reliability", layout="wide")
    st.title("Agent Reliability")
    page = int(st.sidebar.number_input("Run history page", min_value=1, step=1, value=1))
    st.sidebar.button("Refresh")
    try:
        stats = fetch("/metrics")
        runs = fetch(f"/runs?limit=50&offset={(page - 1) * 50}")
    except (httpx.HTTPError, ValueError):
        st.error("Could not load run history. Check the API and refresh.")
        return
    top = [
        ("Total runs", stats["total_runs"]), ("Succeeded", stats["successful_runs"]),
        ("Failed", stats["failed_runs"]), ("Blocked runs", stats["blocked_runs"]),
    ]
    bottom = [
        ("Average confidence", number(stats["average_confidence"], "{:.2f}")),
        ("Guardrail violations", stats["guardrail_violations"]),
        ("Blocked tool calls", stats["blocked_tool_calls"]),
        ("Retry success", number(stats["retry_success_rate"], "{:.0%}")),
        ("Average latency", number(stats["average_latency_ms"], "{:.1f} ms")),
    ]
    for row in (top, bottom):
        for column, (label, value) in zip(st.columns(len(row)), row):
            column.metric(label, value)
    st.subheader("Supervisor decisions")
    st.bar_chart([
        {"Decision": key.title(), "Count": value} for key, value in stats["supervisor_decisions"].items()
    ], x="Decision", y="Count")
    st.subheader("Run history")
    if not runs:
        st.info("No runs on this page.")
        return
    by_id = {run["id"]: run for run in runs}
    selected = st.selectbox(
        "Run", list(by_id),
        format_func=lambda key: f"{by_id[key]['status'].title()} · {by_id[key]['prompt'][:100]} · {key[:8]}",
    )
    run = by_id[selected]
    st.text(run["prompt"])
    st.caption(f"Run {selected} · {run['started_at']} · {run['provider']}")
    if run["response"]:
        st.code(run["response"], language=None)
    if run["error"]:
        st.text(run["error"])
    try:
        if run["status"] != "running" and st.button("Replay recorded run"):
            saved = fetch(f"/runs/{selected}/replay", "POST")
            st.success("Replayed from stored events. Tools executed: 0. Provider calls: 0.")
            events = [frame["event"] for frame in saved["frames"]]
        else:
            events = fetch(f"/runs/{selected}/trace")["events"]
    except (httpx.HTTPError, ValueError, KeyError):
        st.error("Could not load this trace. Refresh to retry.")
        return
    for event in events:
        render_event(event)


if __name__ == "__main__":
    main()
