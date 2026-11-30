# ⚡ AgentFlow: a governed, unattended AI-agent platform

AgentFlow runs business tasks **on its own, on a schedule**, using an LLM that can only act through
**allow-listed, validated, audited tools**. Risky actions pause for **human approval**. Personal data is
**redacted before it reaches the model**. Failures are **retried, bounded, alerted and recovered**.

> **Example, runs every morning with nobody watching:** "Find the most critical customer complaints from the
> last 24 hours and prepare a report." The agent fetches data (names pseudonymised, emails/phones/cards redacted),
> computes stats, saves a report. If the task also says *"email it to the manager"*, the run **pauses for approval**, and
> if nobody answers within 24h the email is **auto-denied**.

Works **offline with no API key** (mock agent) and with any OpenAI-compatible model via three env vars.
Also usable as an **MCP server** from Claude Desktop / Claude Code.

## What makes it production-minded

| Concern | What AgentFlow does | Where |
|---|---|---|
| **Runs unattended** | Scheduler thread starts recurring runs; never overlaps runs; survives crashing jobs | `scheduler.py` |
| **Stuck runs** | Watchdog kills runs with no progress; a zombie thread can't resurrect them | `scheduler.py`, `runner.py` |
| **Broken jobs** | Circuit breaker disables a schedule after N consecutive failures + alert | `scheduler.py` |
| **Human in the loop** | `sensitive` tools pause the run; un-answered approvals auto-deny after a TTL | `graph.py`, `scheduler.py` |
| **Tool safety** | Allowlist, Pydantic validation, timeout, bounded retries of transient errors only, idempotent writes | `tools/`, `guardrails.py` |
| **LLM safety/cost** | Step limit, **token budget per run**, bounded retries with backoff, fail-fast on auth errors | `graph.py` |
| **Client data** | PII redaction (email, phone, card+Luhn, PAN, Aadhaar) + stable customer pseudonyms before the model sees data | `redact.py` |
| **Observability** | Run timeline, audit log, token accounting, `/api/stats`, `/api/health` (503 when degraded), alerts + webhook | `main.py`, `alerts.py` |
| **Always-on ops** | Docker: restart policy, health checks, rotated logs, non-root, read-only FS, dropped caps, secrets-as-files, DB backup/restore scripts | `docker-compose*.yml`, `ops/` |
| **Integrations** | MCP server exposing only `read` tools, same guardrails | `mcp_server.py` |
| **Proof it works** | 41 tests + a fault-injection soak test | `tests/`, `soak_test.py` |

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.11+ |
| API | FastAPI, Uvicorn |
| Orchestration | LangGraph (state, nodes, conditional edges) |
| LLM | LangChain `ChatOpenAI` → any OpenAI-compatible API (OpenAI, Groq, Ollama…), or built-in offline mock |
| Validation | Pydantic v2 |
| Data | SQLAlchemy 2: SQLite (local) / PostgreSQL 16 (Docker) |
| Integrations | MCP (official Python SDK, stdio) |
| Frontend | React 18 + TypeScript + Vite (console, schedules, ops, approvals, audit) |
| Packaging | Docker, docker compose, nginx |
| CI / tests | GitHub Actions, pytest (41 tests) |

## Architecture

```mermaid
flowchart TD
    SCH[Scheduler thread<br/>every 15s] -->|due schedule| RUN
    UI[React dashboard] -->|POST /api/runs| API[FastAPI]
    API --> RUN[Runner]
    SCH -.watchdog / approval TTL / circuit breaker.-> DB
    subgraph G[LangGraph workflow]
      A[agent node<br/>token + step budget, LLM retries] -->|tool calls| GU[guard node]
      GU -->|tool results| A
      A -->|no tool calls| E((final answer))
      GU -->|sensitive tool| P((paused: awaiting approval))
    end
    RUN --> G
    A <--> L[LLM: mock or OpenAI-compatible]
    GU --> R[Tool registry = allowlist]
    R --> V[validate → execute w/ timeout+retry → redact PII → truncate → audit]
    V --> T[Tools: DB queries, report, email, calculator]
    G --> DB[(DB: runs, events, approvals, audit, schedules, alerts)]
    DB --> AL[Alerts → dashboard + webhook]
    UI -->|approve / deny| API
    API -->|resume at guard| G
    MCP[MCP client: Claude Desktop/Code] --> MS[mcp_server.py: read tools only] --> V
```

**Core rule:** the model only *proposes* `{tool, arguments}`. The application decides, executes, limits and records.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.11+, Node.js 20+.

```powershell
Set-ExecutionPolicy -Scope Process Bypass     # once per terminal; allows the helper script
.\scripts_dev.ps1 setup                       # venv + pip + npm install
.\scripts_dev.ps1 backend                     # terminal 1 -> http://localhost:8000/docs
.\scripts_dev.ps1 frontend                    # terminal 2 -> http://localhost:5173
```

> **Upgrading from an older copy?** Delete `backend\agentflow.db` (or keep it: columns are auto-migrated).

Open http://localhost:5173:
1. **Schedules** tab: the demo "Daily complaint digest" already ran by itself on first boot. Click *Run now* or add your own.
2. **Runs** tab → *Example 2* → *Run agent*: the run pauses at `send_email`; click **Approve** or **Deny**.
3. **Ops** tab: health, scheduler heartbeat, success rate, token usage, alerts.
4. In a run's timeline, open `fetch_complaints succeeded` → *details*: customers appear as `Customer-xxxxxx` and `redactions` counts the removed emails/phones/cards (Example 2 shows 4). **Audit** tab lists every tool call and its outcome.

Watch it in the terminal instead: `cd backend; .\.venv\Scripts\python.exe demo_cli.py`.

### Docker, always-on (PostgreSQL + nginx)

```powershell
docker compose up -d --build        # UI http://localhost:8080 · API http://localhost:8000/docs
docker compose ps                   # shows health status
docker compose logs -f backend
```
Production-style secrets and VPS deployment: see [docs/DEPLOY.md](docs/DEPLOY.md).

## Real LLM

`backend/.env`:
```env
AGENTFLOW_LLM_PROVIDER=openai
AGENTFLOW_LLM_API_KEY=sk-...
AGENTFLOW_LLM_MODEL=gpt-4o-mini
# AGENTFLOW_LLM_BASE_URL=https://api.groq.com/openai/v1     # other providers
# Free local: BASE_URL=http://localhost:11434/v1 and MODEL=llama3.1 (Ollama)
```
Restart the backend; the header shows the active model. Any model with native tool calling works.

## Prove the reliability yourself

```powershell
.\scripts_dev.ps1 test                                        # 41 tests
cd backend; .\.venv\Scripts\python.exe soak_test.py           # chaos: random model errors + hangs, real scheduler
```
The soak test prints how many failures were injected, how many retries/watchdog kills/alerts the system produced,
and fails if any run is left stuck or the scheduler crashes. Findings are logged in [docs/INCIDENT_LOG.md](docs/INCIDENT_LOG.md).

## MCP server

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
claude mcp add agentflow -- "$PWD\.venv\Scripts\python.exe" "$PWD\mcp_server.py"     # Claude Code
```
Only `read` tools are exposed (never write/sensitive). Calls are validated, redacted and audited like any other.
For Claude Desktop, add the same command to `claude_desktop_config.json` (see header of `mcp_server.py`).

## API

Interactive docs at `/docs`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/runs` | Start a task |
| GET | `/api/runs`, `/api/runs/{id}` | History / detail (timeline, approvals, reports, tokens) |
| POST | `/api/approvals/{id}/decision` | Approve/deny, resumes the run |
| GET/POST/PATCH/DELETE | `/api/schedules`, `/api/schedules/{id}` | Manage recurring tasks |
| POST | `/api/schedules/{id}/run-now` | Trigger a schedule immediately |
| GET | `/api/health` | Liveness/readiness (503 when degraded) |
| GET | `/api/stats`, `/api/alerts`, `/api/audit` | Operations data |
| GET | `/api/tools`, `/api/reports`, `/api/outbox`, `/api/complaints` | Reference data |

Set `AGENTFLOW_API_KEY` to require header `X-API-Key` everywhere except `/api/health`.

## Add your own tool

```python
class LookupOrderArgs(BaseModel):
    order_id: int = Field(..., ge=1)

def lookup_order(ctx: ToolContext, a: LookupOrderArgs):
    return {"order_id": a.order_id, "status": "shipped"}      # call your real API/DB here

register(ToolSpec("lookup_order", "Look up an order by id.", LookupOrderArgs, lookup_order, risk="read"))
```
`risk` is `read`, `write` or `sensitive`. Sensitive = human approval. Read tools are automatically available over MCP.
Raise `ToolTransientError` (retried) or `ToolError` (not retried).

## Project layout

```
backend/
  app/main.py            API, auth, health, stats, schedules
  app/scheduler.py       scheduler thread, watchdog, approval TTL, circuit breaker
  app/alerts.py          incident alerts (DB + webhook)
  app/redact.py          PII redaction + pseudonyms
  app/config.py          typed settings (+ secrets from files)
  app/models.py          tables
  app/tools/             allowlist registry + built-in tools
  app/agent/             graph.py (LangGraph), guardrails.py, llm.py, runner.py
  mcp_server.py          MCP stdio server (read-only tools)
  demo_cli.py            watch a run in the terminal
  soak_test.py           chaos / unattended soak test
  tests/                 41 pytest tests
frontend/src/            React UI
ops/                     backup.sh, restore.sh
docs/                    DEPLOY, RUNBOOK, SECURITY, DECISIONS, INCIDENT_LOG, DEMO_SCRIPT, INTERVIEW_PREP, BUILD_GUIDE
```

## Honest limitations

- `send_email` records to an outbox table; it doesn't send real mail (swap in SMTP/SES inside the tool).
- PII redaction catches structured identifiers (email, phone, card, PAN, Aadhaar) and pseudonymises customer names;
  it cannot find every name/address inside free text. For stricter needs, add a local NER model (Presidio / Ollama) in `redact_text`.
- Auth is one shared API key; production needs per-user auth and per-tool permissions.
- The scheduler and agent runs execute inside the API process. At larger scale, move runs to a queue/worker (Celery/RQ + Redis).
- Real-model behaviour is tested via a fake OpenAI-compatible server and a mock model, not against a live provider in CI.
- The soak test **simulates** failures. See `docs/INCIDENT_LOG.md` for what is simulated vs. observed.

## License

MIT
