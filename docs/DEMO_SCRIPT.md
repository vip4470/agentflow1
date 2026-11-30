# 2-minute demo video script (screen recording)

Record with Loom / OBS / Windows Game Bar (Win+G). Narrate calmly; don't read the screen.

**0:00 — Hook (10s).** "This is AgentFlow: AI agents that run on their own, with guardrails. I'll show it running unattended, pausing for approval, and surviving failures."

**0:10 — Schedules tab (20s).** "This daily digest was started by the scheduler, not by me." Open its run in the Runs tab. Show the timeline: model proposes a tool → guard validates → tool runs → result.

**0:30 — Privacy (15s).** Run **Example 2** (14 days), open the `fetch_complaints succeeded` step → `details`: note `"redactions": 4` and customers shown as `Customer-xxxxxx`. "Names are pseudonyms; emails, phones and card numbers are redacted before the model sees them."

**0:45 — Approval (25s).** Runs tab → Example 2 → Run. It pauses. "Sending email is a sensitive tool, so a human must approve." Show the arguments, click Deny once; show "email not sent". (Optionally run again and Approve.)

**1:10 — Ops tab (15s).** Health, scheduler heartbeat, success rate, token usage, alerts. "Everything is observable."

**1:25 — Resilience (25s).** Terminal: `python soak_test.py --cycles 15`. "Random provider errors and hangs are injected. Retries, the watchdog and alerts keep it bounded; nothing is left stuck."

**1:50 — Close (10s).** "FastAPI, LangGraph, Pydantic, React, Docker, 41 tests, MCP server. Repo link below."

Upload to YouTube (unlisted) or attach to the GitHub README.
