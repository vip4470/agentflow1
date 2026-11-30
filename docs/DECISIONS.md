# Design decisions (ADR-style, short)

## D1. Build our own agent platform vs. use Odoo's native AI agent
**Context:** the target use case is client operations on Odoo (invoices, CRM, inventory…).
**Odoo-native agent is enough when:** the task lives entirely inside Odoo, uses its built-in actions, needs no custom
approval rules, no cross-system data, and the client accepts Odoo's own permission and credit model (IAP credits).
**Build our own when:** the process spans systems (Odoo + email + files + other APIs); we need custom approval policies,
audit logs, PII anonymisation before data reaches an LLM, model/provider choice and cost control, or unattended scheduling
with alerting.
**How AgentFlow maps onto Odoo (design, not yet implemented):** each Odoo operation becomes a registry tool using Odoo's
external JSON-RPC/REST API with a *dedicated low-privilege Odoo user* per client: `search_invoices` (read),
`create_draft_invoice` (write), `confirm_payment` (sensitive → human approval). Odoo's own access rights stay the last line of
defence. Anonymise partner names/emails in tool output (already built). Expose read tools to Claude Code via the MCP server.
**Decision for the demo:** complaints database stands in for Odoo so the project runs anywhere with no licence.

## D2. LangGraph with our own persistence instead of a LangGraph checkpointer
Conversation, approvals, audit and schedules live in one database with one source of truth; approvals survive restarts;
the UI reads the same tables. Checkpointer is a valid alternative if we need time-travel debugging.

## D3. In-process scheduler thread instead of Celery/Redis
Right size for one container and a handful of schedules: zero extra infrastructure, fully testable (`tick()`), and the
failure modes are handled explicitly (watchdog, no-overlap, circuit breaker). Move to a queue/worker when runs must scale
horizontally or run longer than the API process should be trusted with.

## D4. Redact tool *output* before the LLM, not the user's task text
The user writes the task deliberately; the *data pulled from client systems* is where uncontrolled personal data enters. 
Pseudonyms are stable (same customer → same pseudonym) so the agent can still reason about repeat issues.

## D5. Approval TTL auto-denies
Unattended systems must have a safe default. "No human answered" means the sensitive action does not happen, and an alert says so.

## D6. Mock LLM as a first-class provider
Makes demos, tests and chaos experiments deterministic and free, and proves the guard/graph logic is independent of any vendor.

## D7. MCP exposes read tools only
MCP clients have no approval UI in this system. Anything that changes the world stays behind the dashboard approval flow.

## D8. Token budget per run, not just step limit
Steps bound loops; tokens bound cost. A single step with a giant context can still be expensive, so both exist.
Tool output is also truncated and redacted to keep context small.
