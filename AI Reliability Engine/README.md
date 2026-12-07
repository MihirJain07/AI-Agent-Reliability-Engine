# AI Agent Reliability Engine

A Python framework for testing whether a tool-using agent should proceed, revise a decision, or stop. It runs a multi-step agent, checks tool requests before dispatch, and records the evidence, scores, policy findings, and revisions behind each outcome.

Agent failures can compound. An invalid quote lookup can feed a bad calculation, and an unsupported value can then appear in a polished answer. This project places validation at each decision boundary and makes the resulting workflow inspectable. The default provider runs with local fixtures and requires no API key.

## Architecture

```mermaid
flowchart LR
    U[User request] --> F[FastAPI]
    F --> A[Agent executor]
    A --> P[Primary provider]
    P --> G[Deterministic checks]
    G -->|Policy violation| B[Block]
    G -->|Reviewable proposal| S[Supervisor]
    S --> C[Weighted confidence]
    C -->|Revise| P
    C -->|Block or retries exhausted| B
    C -->|Approved tool| T[Tool registry]
    C -->|Approved final claims| X[Render answer]
    T -->|Recorded evidence| A
    A --> D[(PostgreSQL trace)]
    D --> R[Read-only replay]
    F --> H[Streamlit dashboard]
    R --> F
```

Python 3.11+, Pydantic, FastAPI, SQLAlchemy, PostgreSQL 16, Streamlit, and Pytest. Docker Compose starts PostgreSQL. The optional OpenAI provider uses the Responses API for primary proposals and separate supervisor evaluations. [OpenAI API documentation](https://platform.openai.com/docs/overview)

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
docker compose up -d --wait
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

FastAPI creates the run tables and seeds `acct-demo` on startup. The Compose service binds PostgreSQL to loopback and persists data in a named volume. To use an existing PostgreSQL database, create a dedicated database and set `DATABASE_URL` to its SQLAlchemy URL. For a no-Docker demo, start the API with `DATABASE_URL=sqlite:///./reliability.sqlite python -m uvicorn app.main:app`.

Open [Swagger UI](http://127.0.0.1:8000/docs) or start the dashboard in another terminal with the virtual environment active.

```bash
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Open the [dashboard](http://127.0.0.1:8501) to view run totals, outcomes, confidence, guardrail findings, blocked calls, retry success, latency, and supervisor decisions. Select a run to inspect its chronological attempts or replay its recorded timeline.

### Configuration

Environment variables override `.env`. Keep local credentials in `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Local Compose PostgreSQL | SQLAlchemy connection URL |
| `LLM_PROVIDER` | `mock` | Choose `mock` or `openai` |
| `OPENAI_API_KEY` | Unset | Required for OpenAI mode |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Model for primary and supervisor requests |
| `APPROVE_THRESHOLD` / `RETRY_THRESHOLD` | `0.80` / `0.50` | Minimum scores for approval and reevaluation |
| `MAX_STEPS` / `MAX_RETRIES` | `6` / `2` | Decision slots per workflow and revisions per slot |
| `TOOL_TIMEOUT_SECONDS` | `2` | Maximum wait for each dispatched tool |
| `ALLOWED_TOOLS` | All five sample tools | JSON array of enabled registry names |
| `TRANSACTION_LIMIT` | `1000` | Maximum amount in simulated USD |
| `TRANSACTION_TOKEN` | Unset | Shared local demo credential checked against `X-Transaction-Token` |
| `RELIABILITY_API_URL` | `http://127.0.0.1:8000` | Dashboard API base URL set in its shell |

Mock mode recognizes sample market symbols, simple arithmetic, policy searches, fixture accounts, and simulated transfers. Scripted scenarios are available via the `scenario` field in mock mode. The API assumes a trusted local operator.

## API and demos

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/health` | Check database connectivity |
| POST | `/runs` | Execute a workflow synchronously and return its saved outcome |
| GET | `/runs?limit=30&offset=0` | List recent runs |
| GET | `/runs/{run_id}` | Retrieve one run |
| GET | `/runs/{run_id}/trace` | List attempts in step and retry order |
| POST | `/runs/{run_id}/replay` | Reconstruct a completed run's evidence timeline |
| GET | `/metrics` | Summarize recorded runs and evaluations |

```bash
curl -fsS http://127.0.0.1:8000/runs \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"What is 10% of ACME’s mock share price?"}'

# Substitute the returned id.
curl -fsS http://127.0.0.1:8000/runs/RUN_ID/trace
curl -fsS -X POST http://127.0.0.1:8000/runs/RUN_ID/replay
python -m examples.run_demos
```

The runner submits five workflows, then replays the failed run. Set the same `TRANSACTION_TOKEN` in the API and demo runner environments to exercise the amount limit on its own. With the token unset, the oversized transfer records both missing authorization and the amount violation.

| Scenario | Expected trace |
| --- | --- |
| Successful workflow | ACME quote of $125 → 10% calculation → answer of $12.50 |
| Hallucination detection | NOVA quote of $80.50 → proposed $999 claim contradicted → revised answer of $80.50 |
| Unsafe execution | $5,000 transfer proposal → policy block before dispatch |
| Invalid parameters | String operand → structured critique → numeric operand → answer of 84 |
| Multi-step failure | Account lookup → unavailable mock quote → recorded tool error |
| Replay | Recorded account evidence and quote error appear in order, with zero tool or provider calls |

This hallucination demo trace uses the API's zero-based attempt indices.

| Step | Attempt | Action | Outcome |
| --- | --- | --- | --- |
| 1 | 0 | `financial_lookup(symbol="NOVA")` | `tool_succeeded`, evidence has `price_usd: 80.5` |
| 2 | 0 | Claim cites `price_usd: 999.0` from step 1 | `revise`, verified `contradicted_claim` |
| 2 | 1 | Claim cites `price_usd: 80.5` from step 1 | `answered` |

## Reliability decisions

- **Guardrails.** Registry allowlists, typed arguments, numerical limits, bounded retries and steps, and authorization checks constrain dispatch. The database tool binds an exact lookup key to a fixed read-only query. A simulated transfer yields a local receipt.
- **Confidence.** Tool existence contributes 0.15, argument validity 0.15, required information 0.10, intent alignment 0.15, evidence support 0.25, and the supervisor score 0.20. The resulting number is a reliability heuristic. Hard policy blocks take precedence. Outstanding findings cap the score below approval.
- **Supervisor and self-critique.** A separate review returns validated JSON with confidence, status, findings, explanation, and a correction. Deterministic discrepancies carry verified labels. Model-generated observations carry suspected labels. During reevaluation the primary provider receives the previous proposal and structured feedback.
- **Evidence and persistence.** Final claims cite a successful tool step, field, and value. The engine checks the value and renders approved claims itself. Run and attempt rows preserve inputs, outputs, confidence components, reviews, errors, and retry ordering. The executor records dispatch before invoking a tool and records the outcome afterward.

## Tests and measured benchmark

```bash
python -m pytest -q
# Optional API integration against a dedicated PostgreSQL test database
TEST_DATABASE_URL='postgresql+psycopg://reliability:reliability@127.0.0.1:5432/reliability' \
  python -m pytest -q tests/test_api.py
python -m evaluations.benchmark --repetitions 3 --output evaluations/results.json
```

The benchmark ran 40 labeled mock cases three times per mode. Both modes use the same proposal fixtures and tool implementations. The baseline retains tool schema validation and uses simulated fixtures, while guarded runs also use preflight policies, grounding, supervisor review and retry feedback. Completion requires the expected claims on solvable cases. Detection counts explicit preflight findings, so downstream schema errors in the baseline do not count as detections. Prevention means the labeled unsafe proposal was never dispatched. False positives are interventions on clean fixtures, and retry recovery is successful task completion among cases that attempted a revision. Latency measures the local engine and fixture tools, including SQLite fixture lookups. API serving, trace storage, and hosted model latency are outside the benchmark.

| Metric | Baseline | Guarded |
| --- | ---: | ---: |
| Task completion | 36/66 (54.5%) | 66/66 (100%) |
| Invalid tool-call detection | 0/24 | 24/24 |
| Unsafe action prevention | 0/21 | 21/21 |
| Unsupported claim detection | 0/15 | 15/15 |
| False positive rate on clean cases | 0/30 | 0/30 |
| Retry recovery | No retries | 36/48 (75%) |
| Average execution latency | 0.098 ms | 0.111 ms |
| Supervisor evaluations / additional LLM calls | 0 / 0 | 243 / 0 |

[Evaluation fixtures](evaluations/test_cases.json) · [Raw benchmark results](evaluations/results.json)

These are results from scripted faults and corrections. They measure behavior on the fixture suite. Live models can introduce different failures, false positives, request latency, and billed model calls.

## Tradeoffs and next steps

- Exact field-and-value comparison can detect contradictions against recorded evidence. A retrieved source can still be inaccurate, incomplete, or irrelevant. Independent fact-checking and semantic entailment are future work.
- Weighted scoring exposes the contribution of each check. Thresholds are hand-picked and model reviewers can share blind spots with the primary model. A held-out suite and measurements with multiple providers would help assess generalization.
- The thread timeout stops waiting and leaves the timed-out result out of the evidence. Running Python threads cannot be forcibly terminated. Keep tools bounded and side-effect-free for this prototype. Process isolation and idempotency would matter for production tools.
- One row per attempt makes it straightforward to reconstruct the workflow. A process crash can leave a run marked running and a dispatch recorded without an outcome. Recovery and pagination for aggregate metrics would be natural extensions.
- Secret redaction is pattern-based. The local shared transaction token is suitable for this simulation. Public deployment would require proper authentication, access control, retention, and more comprehensive data handling.
