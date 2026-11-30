# Incident log

Format: **what broke → impact → how it was found → fix → prevention.**
Sections are separated by *how* the problem was found, because honesty about that matters.

## A. Found while building and testing (development, not production)

| # | What broke | Impact if shipped | Found by | Fix | Prevention |
|---|---|---|---|---|---|
| 1 | **SQLite returns timezone-naive datetimes** | Scheduler comparisons would crash (`aware` vs `naive`), and the browser would show times shifted by the user's UTC offset (5.5 h in India) | Design review while writing the scheduler | `UTCDateTime` column type: always stores UTC, always returns aware UTC | `test_timestamps_are_timezone_aware_utc` |
| 2 | **Zombie run overwrites the watchdog's verdict**: watchdog marks a hung run failed, then the hung thread wakes up and saves it as `completed` | A real outage would be hidden as a success | Reasoning about the soak test; reproduced in a test | Runner refuses to persist over a "Watchdog" failure | `test_zombie_run_cannot_overwrite_watchdog_verdict` |
| 3 | **Deleting a run while it was executing crashed the error handler** (`NoneType has no attribute status`) | Error swallowed in a background thread, no alert | Unhandled thread traceback in the test output | Guard `if run is not None` | tests run with thread-exception warnings treated as errors |
| 4 | **Aadhaar-number regex also matched 12 digits of a 16-digit number** | Non-card numbers partly redacted | `test_card_like_number_failing_luhn_is_kept` | Regex must not touch digit groups adjacent to other digits | same test |
| 5 | **`mcp` 2.x renamed its API** (`FastMCP` → `MCPServer`) | `pip install mcp` would break the MCP server on a fresh machine | Import error while building | Pinned `mcp>=1.2,<2` in `requirements-mcp.txt` | CI/test imports the server through a real MCP client |
| 6 | **Vite 8 vs `@vitejs/plugin-react` peer-dependency conflict** (`npm ERESOLVE`) on a fresh Windows machine | Frontend could not be installed | First real install on the author's Windows PC | Pinned `vite ~5.4.2` | Version pinned with `~`; lockfile committed |
| 7 | **PowerShell blocks downloaded scripts** (execution policy) | `scripts_dev.ps1` refuses to run | First real run on Windows | Documented `Set-ExecutionPolicy -Scope Process Bypass` + manual commands | README quick-start |

## B. Accelerated soak test (SIMULATED failures: not production)

Command: `python soak_test.py --cycles 30` (real scheduler thread, real graph, chaos wrapper around the model).

| Measure | Result (seed 1, chaos 0.3, hang 0.03) |
|---|---|
| Runs executed | 30 (23 completed, 7 failed, 0 stuck) |
| Injected faults | 32 model errors, 5 hangs |
| Guardrail reactions | 30 automatic LLM retries, 5 watchdog kills, 7 alerts |
| Scheduler | 133 ticks, no crash, no error |
| Verdict | PASS: nothing hung, scheduler never crashed |

Interpretation: the 7 failures are runs where all retries were exhausted or the watchdog killed a hang. The point is that
every failure is **bounded, visible and alerted**, not that nothing fails. Run it with other seeds:
`python soak_test.py --cycles 100 --chaos 0.5 --seed 7`.

## C. Real unattended run (YOU fill this in: this is the most valuable section)

Run AgentFlow for 3 to 7 days on a real always-on machine with a real model (see `DEPLOY.md`), then record what happened.
Typical real findings: key expired or out of credit, provider rate limits, host rebooted (does it come back?), disk/log growth,
a schedule that kept failing, an approval nobody answered, prompt/model producing invalid arguments.

| Date | What broke | Impact | How you found it | Fix | Prevention |
|---|---|---|---|---|---|
| | | | | | |

Do not invent entries. Interviewers will ask follow-ups, and a true small incident beats an impressive made-up one.
