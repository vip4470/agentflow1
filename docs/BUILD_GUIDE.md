# Build guide: why each piece exists

Written as a mentor's walkthrough. For every milestone: **what**, **why**, and **why this option**.

## Milestone 1 - Data + tools (`models.py`, `seed.py`, `tools/`)
- **What:** SQLAlchemy tables, seeded complaints, six tools described by Pydantic models.
- **Why tools first:** an agent is only as useful (and safe) as the actions it can take. Designing the tool
  surface first forces you to decide *what the agent may do*.
- **Why Pydantic args models:** one definition gives you (a) validation, (b) the JSON schema the LLM sees,
  (c) the schema shown in the UI.
- **Why `risk` levels:** read/write/sensitive lets one rule ("sensitive means human approval") protect everything.
- **Why SQLite default, Postgres in Docker:** beginners run it with no install; the same SQLAlchemy code runs on Postgres.

## Milestone 2 - Guardrails (`agent/guardrails.py`)
- **What:** one function every tool call must pass through: allowlist → schema validation → timeout/retry → truncation → audit.
- **Why not trust the prompt:** a prompt like "don't delete data" is a request, not a control. Prompt injection can bypass it.
  Code-level checks cannot be talked out of anything.
- **Why retry only `ToolTransientError`:** retrying a permanent error (bad arguments) wastes time; retrying a non-idempotent
  write could duplicate it. We retry only what we know is temporary.
- **Why `ast` in the calculator:** `eval()` on model output is remote code execution. Test `test_calculator_blocks_code_execution` proves it.
- **Why idempotency keys:** if a run is retried or the model repeats a call, the same report/email isn't created twice.

## Milestone 3 - The LangGraph workflow (`agent/graph.py`)
- **State:** `messages`, `steps`, `status`, `resume`, `error`: everything a step needs.
- **Nodes:** `agent` (ask the LLM) and `guard` (run the tools).
- **Conditional edges:** after `agent`: tool calls → `guard`, otherwise END. After `guard`: needs approval → END (paused), else back to `agent`.
- **Why LangGraph instead of a `while` loop:** the control flow is explicit and inspectable, and adding nodes (planner, critic, summariser) later is a graph edit, not a rewrite.
- **Why a step limit:** an agent can loop forever and burn money. `max_steps` is a hard bound (test: `LoopingLLM`).
- **Why we persist our own state rather than use a LangGraph checkpointer:** the conversation lives in our `runs` table next to approvals and audit, so there's one source of truth and an approval survives a server restart. A checkpointer is a fine alternative once you want time-travel debugging.

## Milestone 4 - Human-in-the-loop
- **Flow:** `guard` sees a sensitive tool → creates a `PendingApproval` row → graph ends with `awaiting_approval`.
  `POST /approvals/{id}/decision` updates the row and calls `resume_run`, which re-enters the graph **at `guard`**.
  Approved → executes. Denied → the model receives `DENIED…` and explains what was skipped.
- **Why re-enter at `guard`:** the model already decided; re-asking it could produce a different (unapproved) action.

## Milestone 5 - LLM adapter (`agent/llm.py`)
- **MockLLM:** a deterministic planner behind the same interface as a real model. It makes the project demoable offline and tests fast and stable.
- **RealLLM:** `ChatOpenAI(...).bind_tools(...)`. Because most providers expose the OpenAI protocol, `base_url` makes it provider-agnostic.
- **Why bind tools only for *describing* them:** LangChain tells the model the schemas; our guard executes. The model never executes anything.

## Milestone 6 - API (`main.py`)
- `POST /runs` returns **202** immediately and runs the graph in a background thread, because agent runs take seconds to minutes.
- Startup marks orphaned `running` runs as `failed`: a crashed server must not leave runs "running" forever.
- Optional `X-API-Key`: the simplest real auth. Replace with JWT/OAuth for multi-user.

## Milestone 7 - Frontend (`frontend/src`)
- Polling every second while a run is active: simplest thing that works. Upgrade path: SSE.
- The **timeline** is the product: it makes the agent's behaviour inspectable, which is what builds trust in agentic systems.
- The **approval card** shows the exact arguments the human is approving.

## Milestone 8 - Ship it
- Docker compose (Postgres + backend + nginx-served UI), GitHub Actions CI, MIT license, README with limitations.

## Milestone 9 - Make it run unattended (`scheduler.py`)
- **Why:** a human clicking "Run" is a demo; a system that runs without you is a product, and it fails in new ways.
- `tick()` does four jobs: watchdog (stuck runs), approval TTL (safe default = deny), start due schedules (never overlapping), circuit breaker (stop paying for a broken job).
- **Why `tick()` is a plain function:** tests call it directly, no threads or sleeps needed.

## Milestone 10 - Operate it (`alerts.py`, `/api/health`, `/api/stats`)
- Alerts go to the DB (dashboard) and a webhook; alerting never raises. Health returns 503 when degraded so monitors/Docker can act.
- Token accounting per run → cost visibility; token budget → cost ceiling.

## Milestone 11 - Protect client data (`redact.py`)
- Redact **tool output** before the model sees it; pseudonymise names with a stable hash. Luhn check keeps order numbers from being destroyed.

## Milestone 12 - Integrations and hardening (`mcp_server.py`, Docker, `ops/`)
- MCP exposes read tools only. Containers: non-root, read-only FS, capabilities dropped, secrets as files, restart policy, health checks, backups.

## Milestone 13 - Prove it (`soak_test.py`, `INCIDENT_LOG.md`)
- Chaos wrapper makes the model fail/hang randomly while the real scheduler runs. Record what broke, honestly.

## Exercises to learn by extending
1. Add `lookup_order` (read) and `refund_order` (sensitive) tools; run "refund order 123".
2. Add a per-tool rate limit in `execute_tool_call`.
3. Add a `critic` node that reviews the final answer and routes back to `agent` once if it finds gaps.
4. Stream events over Server-Sent Events instead of polling.
5. Replace the shared API key with per-user JWTs and add a `user_id` on runs.
6. Build an Odoo read tool (`search_invoices`) using Odoo's JSON-RPC with a dedicated read-only user.
7. Add a local-model anonymiser (Ollama or Presidio) as a second pass in `redact_text`.
8. Add a daily token/cost cap across all runs, not just per run.
