"""Watch the agent think and act, step by step, in your terminal. No server needed.

Run from the backend folder:
    python demo_cli.py
    python demo_cli.py "calculate (12+8)*3"
    python demo_cli.py "Find critical complaints from the last 14 days, prepare a report, then email it to boss@example.com"

Add --auto-approve to skip the question when a sensitive tool needs approval.
"""
import sys
import threading
import time

from sqlalchemy import select

from app.agent.runner import resume_run, start_run
from app.database import SessionLocal, init_db
from app.models import PendingApproval, Run, RunEvent, utcnow
from app.seed import seed_if_empty

DEFAULT = "Find critical complaints from the last 7 days, prepare a report, then email it to boss@example.com"
TAGS = {"llm": "LLM      ", "tool_call": "TOOL RUN ", "tool_result": "TOOL OK  ", "tool_error": "TOOL FAIL",
        "approval": "APPROVAL ", "guardrail": "GUARD    ", "info": "INFO     "}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    auto = "--auto-approve" in sys.argv
    task = args[0] if args else DEFAULT

    init_db()
    seed_if_empty(SessionLocal)
    with SessionLocal() as db:
        run = Run(task=task)
        db.add(run)
        db.commit()
        run_id = run.id

    print(f"\nTASK: {task}\n" + "-" * 70)
    seen = 0

    def show_new_events():
        nonlocal seen
        with SessionLocal() as db:
            evs = db.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > seen)
                             .order_by(RunEvent.id)).all()
        for e in evs:
            ms = f" ({e.duration_ms:.0f} ms)" if e.duration_ms else ""
            print(f"[{TAGS.get(e.kind, e.kind)}] {e.title}{ms}")
            if e.kind in ("llm", "tool_call", "approval") and e.data:
                print(f"            data: {str(e.data)[:200]}")
            seen = e.id

    def run_in_thread(fn):
        t = threading.Thread(target=fn, args=(run_id,))
        t.start()
        while t.is_alive():
            show_new_events()
            time.sleep(0.2)
        t.join()
        show_new_events()

    run_in_thread(start_run)

    while True:
        with SessionLocal() as db:
            run = db.get(Run, run_id)
            appr = db.scalar(select(PendingApproval).where(PendingApproval.run_id == run_id,
                                                           PendingApproval.status == "pending"))
        if run.status != "awaiting_approval" or appr is None:
            break
        print("\n>>> The agent PAUSED. It wants to run a sensitive tool:")
        print(f"    {appr.tool_name}  {appr.arguments}")
        ok = auto or input("    Approve? [y/N] ").strip().lower() == "y"
        with SessionLocal() as db:
            a = db.get(PendingApproval, appr.id)
            a.status, a.decided_at = ("approved" if ok else "denied"), utcnow()
            a.decided_note = "cli"
            db.commit()
        print(f">>> You {'APPROVED' if ok else 'DENIED'} it. Resuming...\n")
        run_in_thread(resume_run)

    with SessionLocal() as db:
        run = db.get(Run, run_id)
    print("-" * 70 + f"\nFINAL STATUS: {run.status}   (LLM steps used: {run.steps})")
    if run.error:
        print("ERROR:", run.error)
    print("\nFINAL ANSWER:\n" + (run.final_answer or "(none)"))


if __name__ == "__main__":
    main()
