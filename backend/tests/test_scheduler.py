"""The unattended behaviour: scheduling, watchdog, approval expiry, circuit breaker."""
from datetime import timedelta

from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.agent.runner import set_llm_for_tests
from app.config import Settings
from app.database import SessionLocal
from app.models import Alert, PendingApproval, Run, Schedule, utcnow
from app.scheduler import Scheduler

S = Settings(scheduler_enabled=False, schedule_max_failures=2, run_timeout_seconds=60, approval_ttl_hours=1)


def sched(settings=S):
    # synchronous launcher: the run finishes inside tick(), so tests need no sleeping/threads
    return Scheduler(SessionLocal, settings, launcher=lambda fn, rid: fn(rid))


def only_schedule(db) -> Schedule:
    return db.scalars(select(Schedule)).one()


def test_due_schedule_runs_by_itself_exactly_once(client):
    s = sched()
    s.tick()  # seeded schedule is due immediately
    with SessionLocal() as db:
        runs = db.scalars(select(Run)).all()
        assert len(runs) == 1 and runs[0].status == "completed" and runs[0].schedule_id
        sc = only_schedule(db)
        assert sc.next_run_at > utcnow() + timedelta(hours=23)
    s.tick()  # accounting pass + nothing due
    with SessionLocal() as db:
        assert len(db.scalars(select(Run)).all()) == 1
        sc = only_schedule(db)
        assert sc.last_status == "completed" and sc.consecutive_failures == 0
    assert s.heartbeat()["ticks"] == 2


def test_schedule_never_overlaps_a_run_waiting_for_approval(client):
    with SessionLocal() as db:
        sc = only_schedule(db)
        sc.task = "Find critical complaints from the last 7 days, prepare a report and email it to boss@example.com"
        db.commit()
    s = sched()
    s.tick()
    with SessionLocal() as db:
        assert db.scalars(select(Run)).one().status == "awaiting_approval"
        only_schedule(db).next_run_at = utcnow() - timedelta(minutes=1)  # due again
        db.commit()
    s.tick()
    with SessionLocal() as db:
        assert len(db.scalars(select(Run)).all()) == 1  # skipped: previous run still waiting


def test_unanswered_approval_expires_and_action_is_denied(client):
    with SessionLocal() as db:
        only_schedule(db).task = "Find critical complaints from the last 7 days, make a report, email it to boss@example.com"
        db.commit()
    s = sched()
    s.tick()
    with SessionLocal() as db:
        appr = db.scalars(select(PendingApproval)).one()
        appr.created_at = utcnow() - timedelta(hours=2)
        db.commit()
    s.tick()  # TTL is 1h -> auto-deny -> run resumes and finishes
    with SessionLocal() as db:
        appr = db.scalars(select(PendingApproval)).one()
        run = db.scalars(select(Run)).one()
        assert appr.status == "denied" and "expired" in appr.decided_note
        assert run.status == "completed" and "not sent" in run.final_answer
        assert any("expired" in a.title.lower() for a in db.scalars(select(Alert)).all())
    assert client.get("/api/outbox").json() == []  # nothing was sent


def test_watchdog_kills_stuck_run(client):
    with SessionLocal() as db:
        db.add(Run(id="stuck1", task="x", status="running", updated_at=utcnow() - timedelta(minutes=10)))
        db.commit()
    sched().tick()
    with SessionLocal() as db:
        r = db.get(Run, "stuck1")
        assert r.status == "failed" and "Watchdog" in r.error
        assert any(a.run_id == "stuck1" for a in db.scalars(select(Alert)).all())


class Broken:
    def invoke(self, messages):
        raise ConnectionError("provider down")


def test_circuit_breaker_disables_repeatedly_failing_schedule(client):
    set_llm_for_tests(Broken())
    s = sched()
    for _ in range(3):
        with SessionLocal() as db:
            sc = only_schedule(db)
            if sc.enabled:
                sc.next_run_at = utcnow() - timedelta(seconds=1)
            db.commit()
        s.tick()  # run (fails)
        s.tick()  # accounting
    with SessionLocal() as db:
        sc = only_schedule(db)
        assert sc.enabled is False and sc.consecutive_failures == 2  # stopped after 2, not 3
        assert len(db.scalars(select(Run)).all()) == 2
        assert any("disabled" in a.title for a in db.scalars(select(Alert)).all())


def test_scheduler_survives_a_crashing_job(client, monkeypatch):
    s = sched()
    monkeypatch.setattr(s, "_watchdog", lambda now: 1 / 0)
    s.tick()
    assert s.ticks == 1 and "ZeroDivisionError" in s.last_error


def test_schedule_api_crud_and_run_now(client):
    sid = client.get("/api/schedules").json()[0]["id"]
    r = client.post("/api/schedules", json={"name": "Hourly check", "task": "calculate 2+2", "interval_minutes": 60})
    assert r.status_code == 201
    new = r.json()
    assert client.patch(f"/api/schedules/{new['id']}", json={"enabled": False}).json()["enabled"] is False
    run = client.post(f"/api/schedules/{new['id']}/run-now").json()
    detail = client.get(f"/api/runs/{run['id']}").json()
    assert detail["status"] == "completed" and detail["schedule_id"] == new["id"]
    assert client.delete(f"/api/schedules/{new['id']}").status_code == 204
    assert client.patch("/api/schedules/nope", json={"enabled": True}).status_code == 404
    assert any(x["id"] == sid for x in client.get("/api/schedules").json())


def test_zombie_run_cannot_overwrite_watchdog_verdict(client):
    """A hung run is killed by the watchdog; if its thread later wakes up it must NOT flip it to completed."""
    import threading
    from app.agent.runner import start_run

    gate = threading.Event()

    class Hangs:
        def invoke(self, messages):
            gate.wait(5)  # simulates a provider call that hangs
            return AIMessage(content="too late")

    set_llm_for_tests(Hangs())
    with SessionLocal() as db:
        db.add(Run(id="zomb", task="do something slow", status="queued"))
        db.commit()
    t = threading.Thread(target=start_run, args=("zomb",))
    t.start()
    import time
    time.sleep(0.3)
    with SessionLocal() as db:  # pretend it has been silent for ages
        db.get(Run, "zomb").updated_at = utcnow() - timedelta(minutes=10)
        db.commit()
    sched().tick()
    gate.set()
    t.join(5)
    with SessionLocal() as db:
        r = db.get(Run, "zomb")
        assert r.status == "failed" and "Watchdog" in r.error
