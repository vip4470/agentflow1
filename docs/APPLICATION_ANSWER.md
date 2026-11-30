# Application form answers (Chef Pixel: AI Agent Engineer)

## Q1. Link to a project you built that runs on its own
`https://github.com/<your-username>/agentflow`   (public repo; add the demo video link at the top of the README)

## Q2. In 3 lines: what does it do, what broke the first time it ran unattended, how did you fix it?

Pick the version that is TRUE for you. Never submit something you didn't actually observe.

### Version A: use this if you have NOT yet done a multi-day real run (honest, simulated)
> AgentFlow is a FastAPI + LangGraph agent platform: a scheduler starts tasks by itself (e.g. a daily complaint digest), the LLM only proposes tool calls, and a guard layer validates them, redacts PII, enforces step/token budgets and pauses sensitive actions for human approval.
> In a fault-injection soak test (random provider errors and hangs), a run my watchdog had killed was later overwritten as "completed" by its still-running thread, which would have hidden a real outage.
> I made the watchdog's verdict final (with a regression test) and added retries, a circuit breaker, approval expiry and alerts; 41 tests and a soak script verify it.

### Version B: use this AFTER your real run (replace the brackets with your real incident from `docs/INCIDENT_LOG.md` section C)
> AgentFlow is a FastAPI + LangGraph agent platform that runs scheduled business tasks unattended with allow-listed tools, PII redaction, token budgets and human approval for sensitive actions.
> The first time it ran on [my VPS / laptop] for [N] days, [WHAT ACTUALLY BROKE, e.g. the LLM key ran out of credit at 3am and the daily run failed silently].
> I fixed it by [WHAT YOU DID, e.g. adding fail-fast on auth errors, a webhook alert and a circuit breaker], and verified it with [a test / the next run].

Tip: Version B with a small true incident is stronger than Version A. Version A is still honest and technical.
