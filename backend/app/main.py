"""FastAPI application: HTTP API in front of the agent.

Endpoints are intentionally thin. The API validates input, stores a Run row,
and hands the actual agent work to a background thread so requests return fast.
The frontend polls GET /api/runs/{id} to watch progress.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from datetime import timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from .agent.events import log_event
from .agent.runner import resume_run, start_run
from .config import get_settings
from .database import SessionLocal, get_db, init_db
from .models import (Alert, AuditLog, Complaint, OutboxEmail, PendingApproval, Report, Run, Schedule, utcnow)
from .schemas import (AlertOut, ApprovalOut, AuditOut, ScheduleIn, SchedulePatch, ScheduleOut, ComplaintOut, DecisionIn, EmailOut, ReportOut, RunCreate,
                      RunDetail, RunSummary, ToolOut)
from .scheduler import Scheduler
from .seed import seed_default_schedule, seed_if_empty
from .tools import all_tools

logging.basicConfig(level=logging.INFO)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if settings.seed_demo_data:
        seed_if_empty(SessionLocal)
        seed_default_schedule(SessionLocal)
    # Crash recovery: a run left "running" by a previous process can never finish.
    with SessionLocal() as db:
        db.execute(update(Run).where(Run.status.in_(["running", "queued"]))
                   .values(status="failed", error="Server restarted while this run was in progress"))
        db.commit()
    scheduler = Scheduler(SessionLocal, settings)
    app.state.scheduler = scheduler
    if settings.scheduler_enabled:
        scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="AgentFlow", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"], allow_headers=["*"],
)


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    # Simple shared-secret auth. Disabled when AGENTFLOW_API_KEY is empty (local dev).
    if settings.api_key and x_api_key != settings.api_key:
        raise HTTPException(401, "Invalid or missing X-API-Key")


@app.get("/api/health")
def health():
    """Liveness + readiness. Returns HTTP 503 when degraded so Docker/uptime monitors can react."""
    checks, ok = {}, True
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        checks["database"], ok = f"error: {type(e).__name__}", False
    sched = app.state.scheduler.heartbeat() if hasattr(app.state, "scheduler") else {"enabled": False}
    if sched.get("enabled"):
        age = sched.get("last_tick_age_seconds")
        stalled = age is None or age > settings.scheduler_tick_seconds * 4 + 5
        checks["scheduler"] = "stalled" if stalled else "ok"
        ok = ok and not stalled
    body = {"status": "ok" if ok else "degraded", "llm_provider": settings.llm_provider,
            "model": settings.llm_model if settings.llm_provider != "mock" else "mock",
            "checks": checks, "scheduler": sched}
    return JSONResponse(body, status_code=200 if ok else 503)


@app.get("/api/stats", dependencies=[Depends(require_api_key)])
def stats(db: Session = Depends(get_db)):
    """Operational numbers for the Ops tab: reliability, cost, volume."""
    by_status = dict(db.execute(select(Run.status, func.count()).group_by(Run.status)).all())
    done = by_status.get("completed", 0) + by_status.get("failed", 0)
    tokens = db.execute(select(func.coalesce(func.sum(Run.input_tokens), 0),
                               func.coalesce(func.sum(Run.output_tokens), 0))).one()
    since = utcnow() - timedelta(hours=24)
    last24 = db.scalar(select(func.count()).select_from(Run).where(Run.created_at >= since)) or 0
    scheduled = db.scalar(select(func.count()).select_from(Run).where(Run.schedule_id.is_not(None))) or 0
    finished = db.scalars(select(Run).where(Run.status.in_(["completed", "failed"])).limit(500)).all()
    avg = (sum((r.updated_at - r.created_at).total_seconds() for r in finished) / len(finished)) if finished else 0
    return {
        "runs_total": sum(by_status.values()), "runs_last_24h": last24, "scheduled_runs": scheduled,
        "by_status": by_status,
        "success_rate": round(by_status.get("completed", 0) / done, 3) if done else None,
        "avg_duration_seconds": round(avg, 2),
        "tokens": {"input": int(tokens[0]), "output": int(tokens[1]), "total": int(tokens[0] + tokens[1])},
        "pending_approvals": db.scalar(select(func.count()).select_from(PendingApproval)
                                       .where(PendingApproval.status == "pending")) or 0,
        "alerts_last_24h": db.scalar(select(func.count()).select_from(Alert).where(Alert.created_at >= since)) or 0,
    }


# ---------------------------------------------------------------- runs
@app.post("/api/runs", response_model=RunSummary, status_code=202, dependencies=[Depends(require_api_key)])
def create_run(body: RunCreate, bg: BackgroundTasks, db: Session = Depends(get_db)):
    run = Run(task=body.task.strip(), status="queued")
    db.add(run)
    db.commit()
    log_event(SessionLocal, run.id, "info", "Task received", {"task": run.task})
    bg.add_task(start_run, run.id)
    return run


@app.get("/api/runs", response_model=list[RunSummary], dependencies=[Depends(require_api_key)])
def list_runs(limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)):
    return db.scalars(select(Run).order_by(Run.created_at.desc()).limit(limit)).all()


@app.get("/api/runs/{run_id}", response_model=RunDetail, dependencies=[Depends(require_api_key)])
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    reports = db.scalars(select(Report).where(Report.run_id == run_id).order_by(Report.created_at)).all()
    emails = db.scalars(select(OutboxEmail).where(OutboxEmail.run_id == run_id).order_by(OutboxEmail.created_at)).all()
    return RunDetail(
        **RunSummary.model_validate(run).model_dump(),
        final_answer=run.final_answer, error=run.error,
        events=run.events, approvals=run.approvals, reports=reports, emails=emails,
    )


@app.delete("/api/runs/{run_id}", status_code=204, dependencies=[Depends(require_api_key)])
def delete_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    if run.status == "running":
        raise HTTPException(409, "Cannot delete a running run")
    db.delete(run)
    db.commit()


# ---------------------------------------------------------------- approvals
@app.get("/api/approvals", response_model=list[ApprovalOut], dependencies=[Depends(require_api_key)])
def list_approvals(status: str | None = None, db: Session = Depends(get_db)):
    q = select(PendingApproval).order_by(PendingApproval.created_at.desc())
    if status:
        q = q.where(PendingApproval.status == status)
    return db.scalars(q).all()


@app.post("/api/approvals/{approval_id}/decision", response_model=ApprovalOut,
          dependencies=[Depends(require_api_key)])
def decide(approval_id: str, body: DecisionIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    appr = db.get(PendingApproval, approval_id)
    if not appr:
        raise HTTPException(404, "Approval not found")
    if appr.status != "pending":
        raise HTTPException(409, f"Already {appr.status}")
    appr.status = "approved" if body.approve else "denied"
    appr.decided_note = body.note
    appr.decided_at = utcnow()
    db.commit()
    bg.add_task(resume_run, appr.run_id)  # continue the paused workflow
    return appr


# ---------------------------------------------------------------- reference data
@app.get("/api/tools", response_model=list[ToolOut], dependencies=[Depends(require_api_key)])
def list_tools():
    return [ToolOut(name=t.name, description=t.description, risk=t.risk,
                    requires_approval=t.requires_approval, parameters=t.args_model.model_json_schema())
            for t in all_tools()]


@app.get("/api/complaints", response_model=list[ComplaintOut], dependencies=[Depends(require_api_key)])
def list_complaints(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    return db.scalars(select(Complaint).order_by(Complaint.created_at.desc()).limit(limit)).all()


@app.get("/api/reports", response_model=list[ReportOut], dependencies=[Depends(require_api_key)])
def list_reports(db: Session = Depends(get_db)):
    return db.scalars(select(Report).order_by(Report.created_at.desc()).limit(50)).all()


@app.get("/api/outbox", response_model=list[EmailOut], dependencies=[Depends(require_api_key)])
def list_outbox(db: Session = Depends(get_db)):
    return db.scalars(select(OutboxEmail).order_by(OutboxEmail.created_at.desc()).limit(50)).all()


@app.get("/api/audit", response_model=list[AuditOut], dependencies=[Depends(require_api_key)])
def list_audit(run_id: str | None = None, db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(200)
    if run_id:
        q = q.where(AuditLog.run_id == run_id)
    return db.scalars(q).all()


# ---------------------------------------------------------------- schedules (the unattended part)
@app.get("/api/schedules", response_model=list[ScheduleOut], dependencies=[Depends(require_api_key)])
def list_schedules(db: Session = Depends(get_db)):
    return db.scalars(select(Schedule).order_by(Schedule.created_at)).all()


@app.post("/api/schedules", response_model=ScheduleOut, status_code=201, dependencies=[Depends(require_api_key)])
def create_schedule(body: ScheduleIn, db: Session = Depends(get_db)):
    s = Schedule(name=body.name, task=body.task.strip(), interval_minutes=body.interval_minutes,
                 enabled=body.enabled, next_run_at=utcnow() + timedelta(minutes=body.interval_minutes))
    db.add(s)
    db.commit()
    return s


@app.patch("/api/schedules/{sid}", response_model=ScheduleOut, dependencies=[Depends(require_api_key)])
def patch_schedule(sid: str, body: SchedulePatch, db: Session = Depends(get_db)):
    s = db.get(Schedule, sid)
    if not s:
        raise HTTPException(404, "Schedule not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    if body.enabled:  # re-enabling resets the circuit breaker
        s.consecutive_failures = 0
        if not s.next_run_at or s.next_run_at < utcnow():
            s.next_run_at = utcnow() + timedelta(minutes=s.interval_minutes)
    db.commit()
    return s


@app.delete("/api/schedules/{sid}", status_code=204, dependencies=[Depends(require_api_key)])
def delete_schedule(sid: str, db: Session = Depends(get_db)):
    s = db.get(Schedule, sid)
    if not s:
        raise HTTPException(404, "Schedule not found")
    db.delete(s)
    db.commit()


@app.post("/api/schedules/{sid}/run-now", response_model=RunSummary, status_code=202,
          dependencies=[Depends(require_api_key)])
def run_schedule_now(sid: str, bg: BackgroundTasks, db: Session = Depends(get_db)):
    s = db.get(Schedule, sid)
    if not s:
        raise HTTPException(404, "Schedule not found")
    run = Run(task=s.task, status="queued", schedule_id=s.id)
    db.add(run)
    db.flush()
    s.last_run_id, s.last_run_at, s.last_status = run.id, utcnow(), None
    db.commit()
    log_event(SessionLocal, run.id, "info", f"Started manually from schedule '{s.name}'", {})
    bg.add_task(start_run, run.id)
    return run


@app.get("/api/alerts", response_model=list[AlertOut], dependencies=[Depends(require_api_key)])
def list_alerts(db: Session = Depends(get_db)):
    return db.scalars(select(Alert).order_by(Alert.id.desc()).limit(100)).all()
