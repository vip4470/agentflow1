"""Tiny helpers that write the run timeline + audit log.

WHY separate sessions per write: the agent runs in a background thread, so it
must not share a SQLAlchemy session with the HTTP request that started it.
"""
from __future__ import annotations

from ..models import AuditLog, RunEvent


def log_event(session_factory, run_id: str, kind: str, title: str, data: dict | None = None,
              duration_ms: float | None = None) -> None:
    with session_factory() as db:
        db.add(RunEvent(run_id=run_id, kind=kind, title=title[:200], data=data or {}, duration_ms=duration_ms))
        db.commit()


def audit(session_factory, run_id: str, tool_name: str, arguments: dict, outcome: str,
          detail: str | None = None) -> None:
    with session_factory() as db:
        db.add(AuditLog(run_id=run_id, tool_name=tool_name, arguments=arguments, outcome=outcome, detail=detail))
        db.commit()
