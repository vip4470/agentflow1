import { useCallback, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  api, getKey, setKey, type Alert, type AuditEntry, type Complaint, type Health, type RunDetail, type RunEvent,
  type RunSummary, type Schedule, type Stats, type Tool,
} from "./api";

const EXAMPLES = [
  "Find the most critical customer complaints from the last 7 days and prepare a report",
  "Find critical complaints from the last 14 days, prepare a report, then email it to boss@example.com",
  "calculate (12+8)*3",
];
const ACTIVE = ["queued", "running"];
const ICON: Record<string, string> = {
  llm: "🧠", tool_call: "🔧", tool_result: "✅", tool_error: "⚠️", approval: "🙋", guardrail: "🛡️", info: "ℹ️",
};

const Badge = ({ status }: { status: string }) => <span className={`badge ${status}`}>{status.replace("_", " ")}</span>;
const when = (iso: string) => new Date(iso).toLocaleString();

type Tab = "runs" | "schedules" | "ops" | "tools" | "data" | "audit";

export default function App() {
  const [tab, setTab] = useState<Tab>("runs");
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState("");
  const [needKey, setNeedKey] = useState(false);
  const [pending, setPending] = useState(0);

  const onError = useCallback((e: unknown) => {
    const msg = e instanceof Error ? e.message : String(e);
    if (msg.startsWith("401")) setNeedKey(true);
    setError(msg);
  }, []);

  useEffect(() => {
    const load = () => {
      api.health().then(setHealth).catch(onError);
      api.pendingApprovals().then((a) => setPending(a.length)).catch(() => {});
    };
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [onError]);

  return (
    <div className="app">
      <header>
        <h1>⚡ AgentFlow</h1>
        <nav>
          {(["runs", "schedules", "ops", "tools", "data", "audit"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t}</button>
          ))}
        </nav>
        <div className="spacer" />
        {pending > 0 && <button className="pill warnpill" onClick={() => setTab("runs")}>🙋 {pending} approval(s) waiting</button>}
        {health && <span className={`pill ${health.status === "ok" ? "okpill" : "badpill"}`}>{health.status === "ok" ? "● healthy" : "● degraded"}</span>}
        {health && <span className="pill">LLM: {health.llm_provider === "mock" ? "mock (offline demo)" : health.model}</span>}
      </header>

      {needKey && (
        <div className="banner">
          API key required:{" "}
          <input type="password" defaultValue={getKey()} onChange={(e) => setKey(e.target.value)} placeholder="X-API-Key" />
          <button onClick={() => { setNeedKey(false); setError(""); location.reload(); }}>Save</button>
        </div>
      )}
      {error && !needKey && <div className="banner error" onClick={() => setError("")}>{error} (click to dismiss)</div>}

      {tab === "runs" && <RunsView onError={onError} />}
      {tab === "schedules" && <SchedulesView onError={onError} />}
      {tab === "ops" && <OpsView onError={onError} health={health} />}
      {tab === "tools" && <ToolsView onError={onError} />}
      {tab === "data" && <DataView onError={onError} />}
      {tab === "audit" && <AuditView onError={onError} />}
    </div>
  );
}

// ------------------------------------------------------------------ Runs
function RunsView({ onError }: { onError: (e: unknown) => void }) {
  const [task, setTask] = useState(EXAMPLES[0]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [busy, setBusy] = useState(false);

  const refreshList = useCallback(() => api.runs().then(setRuns).catch(onError), [onError]);
  const refreshDetail = useCallback(
    () => (selected ? api.run(selected).then(setDetail).catch(onError) : Promise.resolve()), [selected, onError]);

  useEffect(() => { refreshList(); }, [refreshList]);
  useEffect(() => { setDetail(null); refreshDetail(); }, [selected]); // eslint-disable-line

  // Poll while something is in progress (simple + robust; SSE/WebSocket is a possible upgrade).
  const live = detail ? ACTIVE.includes(detail.status) : false;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => { refreshDetail(); refreshList(); }, 1000);
    return () => clearInterval(t);
  }, [live, refreshDetail, refreshList]);

  async function submit() {
    setBusy(true);
    try {
      const r = await api.createRun(task);
      await refreshList();
      setSelected(r.id);
    } catch (e) { onError(e); } finally { setBusy(false); }
  }

  async function decide(id: string, approve: boolean) {
    try { await api.decide(id, approve, approve ? "Approved in dashboard" : "Denied in dashboard"); await refreshDetail(); await refreshList(); }
    catch (e) { onError(e); }
  }

  async function remove(id: string) {
    try { await api.deleteRun(id); if (selected === id) { setSelected(null); setDetail(null); } refreshList(); }
    catch (e) { onError(e); }
  }

  return (
    <div className="layout">
      <aside>
        <h2>New task</h2>
        <textarea value={task} onChange={(e) => setTask(e.target.value)} rows={4} placeholder="Describe what the agent should do…" />
        <div className="chips">
          {EXAMPLES.map((ex, i) => <button key={i} className="chip" onClick={() => setTask(ex)}>Example {i + 1}</button>)}
        </div>
        <button className="primary" disabled={busy || task.trim().length < 5} onClick={submit}>
          {busy ? "Starting…" : "Run agent"}
        </button>

        <h2>History</h2>
        <ul className="runlist">
          {runs.map((r) => (
            <li key={r.id} className={r.id === selected ? "sel" : ""} onClick={() => setSelected(r.id)}>
              <div className="rl-top"><span><Badge status={r.status} />{r.schedule_id && " ⏰"}</span><small>{when(r.created_at)}</small></div>
              <div className="rl-task">{r.task}</div>
            </li>
          ))}
          {runs.length === 0 && <li className="empty">No runs yet. Start one above.</li>}
        </ul>
      </aside>

      <main>
        {!detail && <div className="empty big">Select a run, or create a new task to watch the agent work.</div>}
        {detail && <RunPanel run={detail} onDecide={decide} onDelete={() => remove(detail.id)} />}
      </main>
    </div>
  );
}

function RunPanel({ run, onDecide, onDelete }: { run: RunDetail; onDecide: (id: string, a: boolean) => void; onDelete: () => void }) {
  const pending = run.approvals.filter((a) => a.status === "pending");
  return (
    <div className="panel">
      <div className="panel-head">
        <Badge status={run.status} />
        <h2>{run.task}</h2>
        <small>{run.steps} LLM step(s) · {run.input_tokens + run.output_tokens} tokens</small>
        {run.schedule_id && <span className="pill">⏰ scheduled</span>}
        {!ACTIVE.includes(run.status) && <button className="link danger" onClick={onDelete}>delete</button>}
      </div>

      {pending.map((a) => (
        <div key={a.id} className="approval">
          <strong>🙋 Human approval required: <code>{a.tool_name}</code></strong>
          <p>The agent wants to perform a sensitive action. Review the arguments:</p>
          <pre>{JSON.stringify(a.arguments, null, 2)}</pre>
          <button className="primary" onClick={() => onDecide(a.id, true)}>Approve</button>{" "}
          <button className="danger" onClick={() => onDecide(a.id, false)}>Deny</button>
        </div>
      ))}

      {run.error && <div className="banner error">Run problem: {run.error}</div>}

      {run.final_answer && (
        <section>
          <h3>Final answer</h3>
          <div className="md"><ReactMarkdown>{run.final_answer}</ReactMarkdown></div>
        </section>
      )}

      {run.reports.length > 0 && (
        <section>
          <h3>Saved reports</h3>
          {run.reports.map((r) => (
            <details key={r.id}><summary>{r.title}</summary><div className="md"><ReactMarkdown>{r.body_markdown}</ReactMarkdown></div></details>
          ))}
        </section>
      )}

      {run.emails.length > 0 && (
        <section>
          <h3>Outbox (demo – nothing leaves your machine)</h3>
          {run.emails.map((m) => (
            <details key={m.id}><summary>To {m.to}: {m.subject}</summary><pre>{m.body}</pre></details>
          ))}
        </section>
      )}

      <section>
        <h3>Execution timeline</h3>
        <ol className="timeline">{run.events.map((e) => <Event key={e.id} e={e} />)}</ol>
      </section>
    </div>
  );
}

function Event({ e }: { e: RunEvent }) {
  const hasData = Object.keys(e.data ?? {}).length > 0;
  return (
    <li className={`ev ${e.kind}`}>
      <span className="ic">{ICON[e.kind] ?? "•"}</span>
      <div>
        <div className="ev-title">
          {e.title}
          {e.duration_ms != null && <small> · {e.duration_ms.toFixed(0)} ms</small>}
          <small className="time"> {new Date(e.created_at).toLocaleTimeString()}</small>
        </div>
        {hasData && <details><summary>details</summary><pre>{JSON.stringify(e.data, null, 2)}</pre></details>}
      </div>
    </li>
  );
}

// ------------------------------------------------------------------ Tools / Data / Audit
function useLoad<T>(fn: () => Promise<T>, onError: (e: unknown) => void) {
  const [d, setD] = useState<T | null>(null);
  useEffect(() => { fn().then(setD).catch(onError); }, []); // eslint-disable-line
  return d;
}

function ToolsView({ onError }: { onError: (e: unknown) => void }) {
  const tools = useLoad<Tool[]>(api.tools, onError);
  return (
    <div className="page">
      <h2>Tool allowlist</h2>
      <p className="muted">The agent can only call these. Sensitive tools always pause for human approval.</p>
      <div className="cards">
        {tools?.map((t) => (
          <div className="card" key={t.name}>
            <h3><code>{t.name}</code> <span className={`risk ${t.risk}`}>{t.risk}</span></h3>
            <p>{t.description}</p>
            {t.requires_approval && <p className="warn">🙋 Requires human approval</p>}
            <details><summary>argument schema</summary><pre>{JSON.stringify(t.parameters.properties, null, 2)}</pre></details>
          </div>
        ))}
      </div>
    </div>
  );
}

function DataView({ onError }: { onError: (e: unknown) => void }) {
  const rows = useLoad<Complaint[]>(api.complaints, onError);
  return (
    <div className="page">
      <h2>Demo data: customer complaints</h2>
      <p className="muted">This is the business data the agent's tools query (seeded automatically).</p>
      <table>
        <thead><tr><th>#</th><th>Date</th><th>Customer</th><th>Category</th><th>Severity</th><th>Text</th></tr></thead>
        <tbody>{rows?.map((c) => (
          <tr key={c.id}><td>{c.id}</td><td>{when(c.created_at)}</td><td>{c.customer}</td><td>{c.category}</td>
            <td><span className={`sev ${c.severity}`}>{c.severity}</span></td><td>{c.text}</td></tr>))}
        </tbody>
      </table>
    </div>
  );
}

function AuditView({ onError }: { onError: (e: unknown) => void }) {
  const rows = useLoad<AuditEntry[]>(api.audit, onError);
  return (
    <div className="page">
      <h2>Audit log</h2>
      <p className="muted">Every tool call the agent attempted, with the outcome decided by the guardrails.</p>
      <table>
        <thead><tr><th>Time</th><th>Run</th><th>Tool</th><th>Outcome</th><th>Detail</th><th>Arguments</th></tr></thead>
        <tbody>{rows?.map((a) => (
          <tr key={a.id}><td>{when(a.created_at)}</td><td><code>{a.run_id}</code></td><td><code>{a.tool_name}</code></td>
            <td><span className={`out ${a.outcome}`}>{a.outcome}</span></td><td>{a.detail}</td>
            <td><code className="args">{JSON.stringify(a.arguments)}</code></td></tr>))}
        </tbody>
      </table>
    </div>
  );
}


// ------------------------------------------------------------------ Schedules (the unattended part)
function SchedulesView({ onError }: { onError: (e: unknown) => void }) {
  const [rows, setRows] = useState<Schedule[]>([]);
  const [form, setForm] = useState({ name: "", task: "", interval_minutes: 60 });
  const load = useCallback(() => api.schedules().then(setRows).catch(onError), [onError]);
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [load]);

  const act = (fn: () => Promise<unknown>) => fn().then(load).catch(onError);
  return (
    <div className="page">
      <h2>Schedules</h2>
      <p className="muted">
        Recurring tasks the backend starts <b>by itself</b>. Safety built in: runs never overlap, a schedule that fails
        repeatedly is switched off (circuit breaker), and un-answered approvals auto-deny.
      </p>
      <table>
        <thead><tr><th>Name</th><th>Task</th><th>Every</th><th>Next run</th><th>Last result</th><th>Failures</th><th></th></tr></thead>
        <tbody>{rows.map((s) => (
          <tr key={s.id}>
            <td><b>{s.name}</b><br /><span className={`badge ${s.enabled ? "completed" : "failed"}`}>{s.enabled ? "enabled" : "disabled"}</span></td>
            <td>{s.task}</td>
            <td>{s.interval_minutes} min</td>
            <td>{s.next_run_at ? when(s.next_run_at) : "-"}</td>
            <td>{s.last_status ? <span className={`badge ${s.last_status}`}>{s.last_status}</span> : "-"}</td>
            <td>{s.consecutive_failures}</td>
            <td className="actions">
              <button onClick={() => act(() => api.runScheduleNow(s.id))}>Run now</button>{" "}
              <button onClick={() => act(() => api.patchSchedule(s.id, { enabled: !s.enabled }))}>{s.enabled ? "Disable" : "Enable"}</button>{" "}
              <button className="danger" onClick={() => act(() => api.deleteSchedule(s.id))}>Delete</button>
            </td>
          </tr>))}
          {rows.length === 0 && <tr><td colSpan={7} className="empty">No schedules yet.</td></tr>}
        </tbody>
      </table>

      <h3 style={{ marginTop: 28 }}>New schedule</h3>
      <div className="form">
        <input placeholder="Name (e.g. Morning digest)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <textarea rows={2} placeholder="Task for the agent" value={form.task} onChange={(e) => setForm({ ...form, task: e.target.value })} />
        <label>Run every <input type="number" min={1} value={form.interval_minutes} style={{ width: 90 }}
          onChange={(e) => setForm({ ...form, interval_minutes: Number(e.target.value) })} /> minutes</label>
        <button className="primary" style={{ width: 160 }} disabled={form.name.length < 2 || form.task.length < 5}
          onClick={() => act(() => api.createSchedule(form).then(() => setForm({ name: "", task: "", interval_minutes: 60 })))}>Create</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Ops
function OpsView({ onError, health }: { onError: (e: unknown) => void; health: Health | null }) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  useEffect(() => {
    const load = () => { api.stats().then(setStats).catch(onError); api.alerts().then(setAlerts).catch(onError); };
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [onError]);
  const Stat = ({ label, value, sub }: { label: string; value: string | number; sub?: string }) => (
    <div className="card stat"><div className="muted">{label}</div><div className="big-num">{value}</div>{sub && <small className="muted">{sub}</small>}</div>
  );
  return (
    <div className="page">
      <h2>Operations</h2>
      <div className="cards">
        <Stat label="System health" value={health?.status ?? "…"}
          sub={health?.checks ? Object.entries(health.checks).map(([k, v]) => `${k}: ${v}`).join(" · ") : ""} />
        <Stat label="Scheduler heartbeat" value={health?.scheduler?.enabled ? `${health.scheduler.ticks} ticks` : "off"}
          sub={health?.scheduler?.last_tick_age_seconds != null ? `last tick ${health.scheduler.last_tick_age_seconds.toFixed(0)}s ago` : ""} />
        <Stat label="Success rate" value={stats?.success_rate != null ? `${(stats.success_rate * 100).toFixed(0)}%` : "-"}
          sub={stats ? Object.entries(stats.by_status).map(([k, v]) => `${v} ${k}`).join(", ") : ""} />
        <Stat label="Runs (24h / scheduled / total)" value={stats ? `${stats.runs_last_24h} / ${stats.scheduled_runs} / ${stats.runs_total}` : "-"}
          sub={stats ? `avg ${stats.avg_duration_seconds}s per run` : ""} />
        <Stat label="Tokens used" value={stats?.tokens.total ?? "-"} sub={stats ? `in ${stats.tokens.input} · out ${stats.tokens.output}` : ""} />
        <Stat label="Waiting for approval" value={stats?.pending_approvals ?? "-"} sub={stats ? `${stats.alerts_last_24h} alert(s) in 24h` : ""} />
      </div>

      <h3 style={{ marginTop: 28 }}>Alerts & incidents</h3>
      <table>
        <thead><tr><th>Time</th><th>Level</th><th>Title</th><th>Detail</th><th>Run</th></tr></thead>
        <tbody>{alerts.map((a) => (
          <tr key={a.id}><td>{when(a.created_at)}</td><td><span className={`out ${a.level === "error" ? "failed" : a.level === "warning" ? "rejected" : "executed"}`}>{a.level}</span></td>
            <td>{a.title}</td><td>{a.detail}</td><td><code>{a.run_id}</code></td></tr>))}
          {alerts.length === 0 && <tr><td colSpan={5} className="empty">No alerts. Quiet is good.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
