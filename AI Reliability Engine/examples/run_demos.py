import argparse

import httpx

from app.agents.providers import DEMO_PROMPTS
from app.config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the five mock workflows and replay the failed one.")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    token = Settings().transaction_token
    headers = {"X-Transaction-Token": token.get_secret_value()} if token else {}
    with httpx.Client(base_url=args.api, timeout=60, headers=headers) as client:
        failed_id = None
        for scenario, prompt in DEMO_PROMPTS.items():
            reply = client.post("/runs", json={"scenario": scenario, "prompt": prompt})
            reply.raise_for_status()
            run = reply.json()
            print(f"{scenario:14} {run['status']:10} {run['id']}  {run['response'] or run['error']}")
            if scenario == "tool_failure":
                failed_id = run["id"]
        reply = client.post(f"/runs/{failed_id}/replay")
        reply.raise_for_status()
        replay = reply.json()
        for frame in replay["frames"]:
            event = frame["event"]
            print(f"Replay step {event['step']}: {event['tool']} → {event['outcome']}")
        print(f"Replay executed {replay['tools_executed']} tools and made {replay['provider_calls']} provider calls.")


if __name__ == "__main__":
    main()
