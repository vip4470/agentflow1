# Runbook: when something goes wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| `/api/health` returns 503, `scheduler: stalled` | Scheduler thread died or the process is overloaded | `docker compose restart backend`; check `docker compose logs backend`; open an incident |
| `/api/health` 503, `database: error` | Postgres down / wrong password | `docker compose ps`; `docker compose logs db`; verify `POSTGRES_PASSWORD` |
| Alert "Run failed: LLM call failed: AuthenticationError" | API key invalid/expired/out of credit | Rotate the key in `secrets/llm_api_key.txt`, `docker compose restart backend` |
| Alert "Run failed: LLM call failed: RateLimit/Timeout" | Provider throttling or outage (already retried 2×) | Wait, or switch `AGENTFLOW_LLM_BASE_URL`/model; schedule will retry next interval |
| Alert "Schedule '…' disabled" | N consecutive failures: circuit breaker | Fix the cause (see the failed runs' timelines), then **Enable** it in the Schedules tab |
| Alert "Stuck run killed by watchdog" | A model/tool call hung > run timeout | Open the run timeline, find the last event; lower `AGENTFLOW_TOOL_TIMEOUT_SECONDS` or fix the tool |
| Alert "Approval expired (auto-denied)" | Nobody answered within TTL | Expected safe behaviour. Re-run if the action is still wanted; consider a shorter TTL or an alert owner |
| Run failed: "token budget … exceeded" | Task too large or agent looping | Inspect the timeline; raise `AGENTFLOW_MAX_TOKENS_PER_RUN` only if the task legitimately needs it |
| Dashboard shows 401 | API key required | Enter the `X-API-Key` value in the banner |
| Disk filling | Logs/DB growth | Logs are rotated; prune old runs (`DELETE /api/runs/{id}`), check backup retention |

## Debugging a failed run (5 minutes)
1. **Runs tab** → open the run → read the **timeline** top to bottom. The last green item is where it was fine.
2. Expand `details` on the first red/orange item: arguments, outcome, redaction count, duration.
3. **Audit tab** shows the guard's verdict for each tool call (`executed` / `rejected` / `failed` / `approved`).
4. Reproduce offline: `python demo_cli.py "<same task>"` with `AGENTFLOW_LLM_PROVIDER=mock`.
5. Add a test that fails the same way before fixing (see `tests/test_scheduler.py` for patterns).

## Incident checklist
1. Acknowledge: note the time and the alert text.
2. Contain: disable the schedule (Schedules tab) if it is repeating the failure or spending budget.
3. Diagnose with the steps above. 4. Fix and **Enable**. 5. Record it in `docs/INCIDENT_LOG.md` (what broke, impact, fix, prevention).

## Rotating secrets
Replace the file under `secrets/`, then `docker compose restart backend`. Never paste keys into chat, issues or commits.
