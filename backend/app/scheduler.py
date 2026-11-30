"""The unattended part: a background thread that runs recurring tasks by itself and
keeps the system healthy while nobody is watching.

Every `tick` it does four jobs:
  1. WATCHDOG        runs stuck in "running" longer than run_timeout_seconds are marked failed
  2. APPROVAL TTL    approvals nobody answered within approval_ttl_hours are auto-DENIED
                     (safe default: no human answer = the sensitive action does NOT happen)
  3. SCHEDULES       due schedules start a new Run (never two overlapping runs of one schedule)
  4. CIRCUIT BREAKER a schedule that fails N times in a row is disabled and an alert is raised
                     (stops a broken job from burning LLM budget every day)

`tick()` is a plain function so tests can call it directly without threads or sleeping.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta
from typing import Callable

from sqlalchemy import select

from .alerts import send_alert
from .config import Settings
from .agent.events import log_event
from .agent.runner import resume_run, start_run
from .models import PendingApproval, Run, Schedule, utcnow

log = logging.getLogger("agentflow.scheduler")
ACTIVE = ("queued", "running")


def _thread_launcher(fn: Callable[[str], None], run_id: str) -> None:
    threading.Thread(target=fn, args=(run_id,), daemon=True, name=f"run-{run_id}").start()


class Scheduler:
    def __init__(self, session_factory, settings: Settings, launcher=_thread_launcher):
        self.sf, self.settings, self.launch = session_factory, settings, launcher
        self.last_tick_at = None
        self.ticks = 0
        self.last_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ one pass
    def tick(self, now=None) -> None:
        now = now or utcnow()
        for job in (self._watchdog, self._expire_approvals, self._finish_accounting, self._start_due):
            try:
                job(now)
            except Exception as e:  # one failing job must never kill the scheduler
                self.last_error = f"{job.__name__}: {type(e).__name__}: {e}"
                log.exception("scheduler job %s failed", job.__name__)
        self.last_tick_at, self.ticks = now, self.ticks + 1

    def _watchdog(self, now) -> None:
        cutoff = now - timedelta(seconds=self.settings.run_timeout_seconds)
        with self.sf() as db:
            stuck = db.scalars(select(Run).where(Run.status.in_(ACTIVE), Run.updated_at < cutoff)).all()
            ids = [r.id for r in stuck]
            for r in stuck:
                r.status, r.error = "failed", f"Watchdog: no progress for {self.settings.run_timeout_seconds}s"
            db.commit()
        for rid in ids:
            log_event(self.sf, rid, "guardrail", "Watchdog killed a stuck run", {})
            send_alert(self.sf, self.settings, "error", "Stuck run killed by watchdog", rid, rid)

    def _expire_approvals(self, now) -> None:
        cutoff = now - timedelta(hours=self.settings.approval_ttl_hours)
        with self.sf() as db:
            old = db.scalars(select(PendingApproval).where(
                PendingApproval.status == "pending", PendingApproval.created_at < cutoff)).all()
            todo = [(a.id, a.run_id, a.tool_name) for a in old]
            for a in old:
                a.status, a.decided_note, a.decided_at = "denied", "Auto-denied: approval expired", now
            db.commit()
        for _id, run_id, tool in todo:
            send_alert(self.sf, self.settings, "warning", "Approval expired (auto-denied)", f"{tool} in run {run_id}", run_id)
            self.launch(resume_run, run_id)  # let the run finish gracefully, knowing the action was denied

    def _finish_accounting(self, now) -> None:
        """Update each schedule's health from the outcome of its latest run (circuit breaker)."""
        tripped = []
        with self.sf() as db:
            for s in db.scalars(select(Schedule).where(Schedule.last_run_id.is_not(None))).all():
                run = db.get(Run, s.last_run_id)
                if run is None or run.status not in ("completed", "failed") or s.last_status == run.status:
                    continue
                s.last_status = run.status
                s.consecutive_failures = 0 if run.status == "completed" else s.consecutive_failures + 1
                if s.enabled and s.consecutive_failures >= self.settings.schedule_max_failures:
                    s.enabled = False
                    tripped.append((s.name, s.consecutive_failures))
            db.commit()
        for name, n in tripped:
            send_alert(self.sf, self.settings, "error", f"Schedule '{name}' disabled",
                       f"{n} consecutive failures - circuit breaker opened. Fix the cause, then re-enable it.")

    def _start_due(self, now) -> None:
        launched = []
        with self.sf() as db:
            due = db.scalars(select(Schedule).where(
                Schedule.enabled.is_(True), Schedule.next_run_at.is_not(None), Schedule.next_run_at <= now)).all()
            for s in due:
                prev = db.get(Run, s.last_run_id) if s.last_run_id else None
                if prev is not None and prev.status in (*ACTIVE, "awaiting_approval"):
                    continue  # never overlap: previous run still working or waiting for a human
                run = Run(task=s.task, status="queued", schedule_id=s.id)
                db.add(run)
                db.flush()
                s.last_run_id, s.last_run_at, s.last_status = run.id, now, None
                s.next_run_at = now + timedelta(minutes=s.interval_minutes)
                launched.append((run.id, s.name))
            db.commit()
        for run_id, name in launched:
            log_event(self.sf, run_id, "info", f"Started by schedule '{name}'", {})
            self.launch(start_run, run_id)

    # ------------------------------------------------------------------ thread
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self._thread.start()
        log.info("scheduler started (tick %.0fs)", self.settings.scheduler_tick_seconds)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self.settings.scheduler_tick_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def heartbeat(self) -> dict:
        age = (utcnow() - self.last_tick_at).total_seconds() if self.last_tick_at else None
        return {"enabled": self.settings.scheduler_enabled, "ticks": self.ticks,
                "last_tick_age_seconds": age, "last_error": self.last_error}
