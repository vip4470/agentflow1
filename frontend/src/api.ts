// Typed client for the FastAPI backend. All calls go through request() so the
// optional API key and error handling live in exactly one place.

export type RunStatus = "queued" | "running" | "awaiting_approval" | "completed" | "failed";

export interface RunSummary { id: string; task: string; status: RunStatus; steps: number; input_tokens: number; output_tokens: number; schedule_id: string | null; created_at: string; updated_at: string }
export interface RunEvent { id: number; kind: string; title: string; data: Record<string, any>; duration_ms: number | null; created_at: string }
export interface Approval { id: string; run_id: string; tool_name: string; arguments: Record<string, any>; status: "pending" | "approved" | "denied"; decided_note: string | null; created_at: string; decided_at: string | null }
export interface Report { id: string; run_id: string; title: string; body_markdown: string; created_at: string }
export interface Email { id: string; run_id: string; to: string; subject: string; body: string; created_at: string }
export interface RunDetail extends RunSummary { final_answer: string | null; error: string | null; events: RunEvent[]; approvals: Approval[]; reports: Report[]; emails: Email[] }
export interface Tool { name: string; description: string; risk: "read" | "write" | "sensitive"; requires_approval: boolean; parameters: Record<string, any> }
export interface Complaint { id: number; customer: string; category: string; severity: string; text: string; created_at: string }
export interface AuditEntry { id: number; run_id: string; tool_name: string; arguments: Record<string, any>; outcome: string; detail: string | null; created_at: string }
export interface Health { status: string; llm_provider: string; model: string; checks?: Record<string, string>; scheduler?: { enabled: boolean; ticks: number; last_tick_age_seconds: number | null; last_error: string | null } }
export interface Schedule { id: string; name: string; task: string; interval_minutes: number; enabled: boolean; next_run_at: string | null; last_run_at: string | null; last_run_id: string | null; last_status: string | null; consecutive_failures: number }
export interface Alert { id: number; level: string; title: string; detail: string | null; run_id: string | null; created_at: string }
export interface Stats { runs_total: number; runs_last_24h: number; scheduled_runs: number; by_status: Record<string, number>; success_rate: number | null; avg_duration_seconds: number; tokens: { input: number; output: number; total: number }; pending_approvals: number; alerts_last_24h: number }

const KEY = "agentflow_api_key";
export const getKey = () => localStorage.getItem(KEY) ?? "";
export const setKey = (k: string) => localStorage.setItem(KEY, k);

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const key = getKey();
  if (key) headers["X-API-Key"] = key;
  const res = await fetch(`/api${path}`, { ...init, headers: { ...headers, ...(init.headers as any) } });
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export const api = {
  // health returns HTTP 503 when degraded, but the body is still useful, so read it either way
  health: () => fetch("/api/health").then((r) => r.json() as Promise<Health>),
  runs: () => request<RunSummary[]>("/runs"),
  run: (id: string) => request<RunDetail>(`/runs/${id}`),
  createRun: (task: string) => request<RunSummary>("/runs", { method: "POST", body: JSON.stringify({ task }) }),
  deleteRun: (id: string) => request<void>(`/runs/${id}`, { method: "DELETE" }),
  decide: (id: string, approve: boolean, note?: string) =>
    request<Approval>(`/approvals/${id}/decision`, { method: "POST", body: JSON.stringify({ approve, note }) }),
  tools: () => request<Tool[]>("/tools"),
  complaints: () => request<Complaint[]>("/complaints?limit=100"),
  audit: () => request<AuditEntry[]>("/audit"),
  stats: () => request<Stats>("/stats"),
  alerts: () => request<Alert[]>("/alerts"),
  pendingApprovals: () => request<Approval[]>("/approvals?status=pending"),
  schedules: () => request<Schedule[]>("/schedules"),
  createSchedule: (b: { name: string; task: string; interval_minutes: number }) =>
    request<Schedule>("/schedules", { method: "POST", body: JSON.stringify(b) }),
  patchSchedule: (id: string, b: Partial<Pick<Schedule, "enabled" | "task" | "interval_minutes" | "name">>) =>
    request<Schedule>(`/schedules/${id}`, { method: "PATCH", body: JSON.stringify(b) }),
  deleteSchedule: (id: string) => request<void>(`/schedules/${id}`, { method: "DELETE" }),
  runScheduleNow: (id: string) => request<RunSummary>(`/schedules/${id}/run-now`, { method: "POST" }),
};
