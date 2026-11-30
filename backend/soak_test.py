"""Accelerated "unattended" soak test with fault injection.

Runs the REAL scheduler thread and REAL agent graph for many cycles, while a chaos wrapper makes the
LLM fail randomly (transient errors) or hang. Afterwards it prints what the guardrails did.

    python soak_test.py                 # 40 cycles
    python soak_test.py --cycles 100 --chaos 0.4 --seed 7

NOTE: this is a simulation of failures, not a substitute for running the agent for real days on a real
host with a real model. Use it to prove the safety nets work, then do the real run and log what happened.
"""
import argparse
import os
import random
import tempfile
import time
from datetime import timedelta

ap = argparse.ArgumentParser()
ap.add_argument("--cycles", type=int, default=40)
ap.add_argument("--chaos", type=float, default=0.3, help="probability a model call fails")
ap.add_argument("--hang", type=float, default=0.03, help="probability a model call hangs")
ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args()

tmp = tempfile.mkdtemp()
os.environ.update({
    "AGENTFLOW_DATABASE_URL": f"sqlite:///{tmp}/soak.db", "AGENTFLOW_SCHEDULER_ENABLED": "false",
    "AGENTFLOW_RUN_TIMEOUT_SECONDS": "6", "AGENTFLOW_LLM_RETRY_BACKOFF_SECONDS": "0.05",
    "AGENTFLOW_SCHEDULE_MAX_FAILURES": "1000", "AGENTFLOW_SCHEDULER_TICK_SECONDS": "0.3",
})

from sqlalchemy import func, select  # noqa: E402

from app.agent.llm import MockLLM  # noqa: E402
from app.agent.runner import set_llm_for_tests  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.models import Alert, Run, RunEvent, Schedule, utcnow  # noqa: E402
from app.scheduler import Scheduler  # noqa: E402
from app.seed import seed_default_schedule, seed_if_empty  # noqa: E402

rng = random.Random(args.seed)
stats = {"injected_errors": 0, "injected_hangs": 0}


class ChaosLLM:
    """Wraps the mock model and randomly breaks it, like a flaky provider would."""
    def __init__(self):
        self.inner = MockLLM()

    def invoke(self, messages):
        x = rng.random()
        if x < args.hang:
            stats["injected_hangs"] += 1
            time.sleep(8)  # longer than run_timeout_seconds -> watchdog must step in
        elif x < args.hang + args.chaos:
            stats["injected_errors"] += 1
            raise rng.choice([TimeoutError("provider timeout"), ConnectionError("connection reset"),
                              RuntimeError("503 service unavailable")])
        return self.inner.invoke(messages)


init_db()
seed_if_empty(SessionLocal)
seed_default_schedule(SessionLocal)
set_llm_for_tests(ChaosLLM())
sched = Scheduler(SessionLocal, get_settings())
sched.start()
print(f"soak: {args.cycles} cycles, chaos={args.chaos}, hang={args.hang}, seed={args.seed}")

for i in range(args.cycles):
    with SessionLocal() as db:  # simulate "the next day arrived"
        s = db.scalars(select(Schedule)).one()
        s.next_run_at = utcnow() - timedelta(seconds=1)
        s.enabled = True
        db.commit()
    deadline = time.time() + 20
    while time.time() < deadline:
        time.sleep(0.2)
        with SessionLocal() as db:
            n_done = db.scalar(select(func.count()).select_from(Run).where(Run.status.in_(["completed", "failed"])))
        if n_done >= i + 1:
            break
sched.stop()

with SessionLocal() as db:
    by = dict(db.execute(select(Run.status, func.count()).group_by(Run.status)).all())
    retries = db.scalar(select(func.count()).select_from(RunEvent).where(RunEvent.title.like("LLM call failed, retry%")))
    wd = db.scalar(select(func.count()).select_from(Run).where(Run.error.like("Watchdog%")))
    alerts = db.scalar(select(func.count()).select_from(Alert))
    stuck = db.scalar(select(func.count()).select_from(Run).where(Run.status.in_(["running", "queued"])))
total = sum(by.values())
print("\n=== SOAK RESULT ===")
print(f"runs: {total}  by status: {by}")
print(f"injected: {stats['injected_errors']} model errors, {stats['injected_hangs']} hangs")
print(f"guardrail reactions: {retries} automatic LLM retries, {wd} watchdog kills, {alerts} alerts raised")
print(f"runs stuck forever: {stuck}   scheduler ticks: {sched.ticks}   scheduler last error: {sched.last_error}")
ok = stuck == 0 and sched.last_error is None and by.get("completed", 0) > 0
print("VERDICT:", "PASS - nothing hung, scheduler never crashed" if ok else "FAIL - investigate")
raise SystemExit(0 if ok else 1)
