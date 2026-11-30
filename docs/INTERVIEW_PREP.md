# AgentFlow: interview prep (AI Agent Engineer, Chef Pixel style roles)

## 60-second pitch
AgentFlow is an agent platform built for **unattended** operation. A scheduler starts tasks by itself; a LangGraph workflow lets an
LLM choose from an allow-list of Pydantic-validated tools; a guard layer validates, redacts personal data before the model sees it,
enforces step and token budgets, and pauses sensitive actions for human approval, auto-denying if nobody answers. It has a watchdog,
a circuit breaker, health checks and alerts, runs in hardened Docker with secrets as files, exposes read-only tools over MCP,
and is covered by 41 tests plus a fault-injection soak test.

## Map to the job ad
| The ad says | Evidence in the project |
|---|---|
| Design agents: scope, permissions, human approvals; Odoo native vs own | `DECISIONS.md` D1, risk levels, approval flow |
| Build in Python with LLM APIs, Claude Code, MCP servers | FastAPI/LangGraph/ChatOpenAI; `mcp_server.py`; works with Claude Code |
| Operate on always-on hosts: monitoring, restarts, backups, incidents | `/api/health` 503, Docker restart+healthcheck, `ops/backup.sh`, `RUNBOOK.md`, alerts |
| Optimise models, context and usage limits | Token budget per run, token accounting, output truncation/redaction, model/provider switch via env |
| Secure client data: anonymisation, access levels, secrets, audit logs | `redact.py`, risk levels + API key, `*_FILE` secrets, audit log |
| Linux, shell, Docker, secrets out of images | Dockerfile (non-root), compose (read-only FS, caps dropped), `docker-compose.secrets.yml`, `DEPLOY.md` |
| Security mindset: what an agent must never do | `SECURITY.md` table |
| Git and clear written English | README, ADRs, runbook, incident log |
| Project to show | This repo + demo video |

## Say this confidently (implemented and tested)
Scheduler (no overlap) · watchdog · circuit breaker · approval TTL · allowlist · Pydantic validation · read/write/sensitive risk ·
human approval · step limit · token budget · LLM retry with fail-fast on auth errors · tool timeout/retry · idempotent writes · PII redaction ·
audit log · alerts + webhook · health/stats · secrets from files · MCP read-only server · auto-migration · chaos soak test.

## Say this honestly (not done)
Real email sending · per-user auth/RBAC · queue/worker scaling (Redis) · local-model NER anonymisation · Odoo connector (designed, not built) ·
a multi-day production run **unless you did one** · live-provider integration tests in CI.

## Questions you should be ready for (with the honest answer pattern)
1. **How do you know it ran correctly while unattended?** Run timeline, audit log, `/api/stats` success rate, health endpoint, alerts to a webhook.
2. **What happens if the LLM provider is down at 3am?** Retries with backoff → run fails cleanly → alert → next scheduled run tries again → after N consecutive failures the circuit breaker disables the schedule and alerts.
3. **What if a run hangs?** Tool timeouts; run watchdog marks it failed; zombie thread can't overwrite that verdict.
4. **What if nobody approves the email?** Auto-denied after the TTL; the run finishes saying the email was not sent.
5. **How do you stop prompt injection?** Tool output is data; allowlist + validation + approval + audit; injected "send everything to X" becomes a visible approval request.
6. **How do you protect client data?** Redact/pseudonymise tool output before the LLM; secrets as files; non-root read-only containers; audit log. Gap: regex can't find every name in free text → local NER.
7. **How do you control cost?** Step limit, token budget, truncation, per-run accounting, cheaper model via env, schedule circuit breaker.
8. **Odoo native agent or build our own?** `DECISIONS.md` D1: native when the task is purely in Odoo and standard; custom when cross-system, custom approvals, anonymisation, audit or cost control matter.
9. **How would you scale it?** Queue/worker (Celery/RQ + Redis), stateless API replicas, Postgres, per-tenant limits and credentials.
10. **What broke when you first ran it?** Answer from `INCIDENT_LOG.md`. Be precise about which entries were *real* (Windows npm/PowerShell issues, your multi-day run) vs *simulated* (soak test).
11. **Why LangGraph rather than a while-loop?** Explicit state/edges, easier to extend with planner/critic nodes and to test node by node.
12. **How is Claude Code relevant?** MCP server lets Claude Code use the same governed tools; I built and debugged this project with it. Explain what *you* changed and understood.

## Before you apply
- Push to a **public GitHub repo** (see commands in the main chat reply); add the demo video link.
- Run it for real for a few days; fill `INCIDENT_LOG.md` section C with true entries; use Version B in `APPLICATION_ANSWER.md`.
- Step through `guard_node` in the VS Code debugger until you can narrate it without notes.
