"""Built-in demo tools for a customer-complaints workflow.

To add your own tool: define an args model + a function, then register() it.
Nothing else in the codebase needs to change.
"""
from __future__ import annotations

import ast
import hashlib
import operator
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..models import Complaint, OutboxEmail, Report
from ..redact import pseudonym
from .registry import ToolContext, ToolError, ToolSpec, register

SEVERITY_ORDER = {"critical": 0, "major": 1, "minor": 2}


def _idem_key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]


# ---------------------------------------------------------------- fetch_complaints
class FetchComplaintsArgs(BaseModel):
    days: int = Field(7, ge=1, le=90, description="Look back this many days")
    severity: Optional[Literal["critical", "major", "minor"]] = Field(
        None, description="Only return complaints of this severity"
    )
    limit: int = Field(25, ge=1, le=50, description="Max rows to return")


def fetch_complaints(ctx: ToolContext, a: FetchComplaintsArgs):
    since = datetime.now(timezone.utc) - timedelta(days=a.days)
    with ctx.session_factory() as db:
        q = select(Complaint).where(Complaint.created_at >= since)
        if a.severity:
            q = q.where(Complaint.severity == a.severity)
        rows = db.scalars(q).all()
    rows.sort(key=lambda r: (SEVERITY_ORDER.get(r.severity, 9), -r.created_at.timestamp()))
    cfg = get_settings()
    who = (lambda n: pseudonym(n, cfg.pii_salt)) if cfg.redact_pii else (lambda n: n)  # names never leave
    return {
        "days": a.days,
        "total_matching": len(rows),
        "returned": min(len(rows), a.limit),
        "complaints": [
            {
                "id": r.id,
                "customer": who(r.customer),
                "category": r.category,
                "severity": r.severity,
                "text": r.text,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows[: a.limit]
        ],
    }


register(ToolSpec(
    "fetch_complaints",
    "Fetch customer complaints from the last N days, optionally filtered by severity. "
    "Most severe first. Read-only.",
    FetchComplaintsArgs, fetch_complaints, risk="read",
))


# ---------------------------------------------------------------- complaint_stats
class StatsArgs(BaseModel):
    days: int = Field(7, ge=1, le=90)


def complaint_stats(ctx: ToolContext, a: StatsArgs):
    since = datetime.now(timezone.utc) - timedelta(days=a.days)
    with ctx.session_factory() as db:
        rows = db.scalars(select(Complaint).where(Complaint.created_at >= since)).all()
    by_sev = Counter(r.severity for r in rows)
    by_cat = Counter(r.category for r in rows)
    top = by_cat.most_common(1)
    return {
        "days": a.days,
        "total": len(rows),
        "by_severity": {k: by_sev.get(k, 0) for k in ("critical", "major", "minor")},
        "by_category": dict(by_cat.most_common()),
        "recurring_issue": top[0][0] if top else None,
        "recurring_issue_count": top[0][1] if top else 0,
    }


register(ToolSpec(
    "complaint_stats",
    "Aggregate statistics (counts by severity and category, top recurring issue) "
    "for complaints in the last N days. Read-only.",
    StatsArgs, complaint_stats, risk="read",
))


# ---------------------------------------------------------------- create_report
class CreateReportArgs(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    body_markdown: str = Field(..., min_length=10, max_length=20000)


def create_report(ctx: ToolContext, a: CreateReportArgs):
    # Idempotency: same run + same content => same key => never a duplicate row,
    # even if the executor retries or the model repeats the call.
    key = _idem_key(ctx.run_id, a.title, a.body_markdown)
    with ctx.session_factory() as db:
        existing = db.scalar(select(Report).where(Report.idempotency_key == key))
        if existing:
            return {"report_id": existing.id, "note": "already existed (idempotent)"}
        rep = Report(run_id=ctx.run_id, title=a.title, body_markdown=a.body_markdown, idempotency_key=key)
        db.add(rep)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(Report).where(Report.idempotency_key == key))
            return {"report_id": existing.id, "note": "already existed (idempotent)"}
        return {"report_id": rep.id, "note": "created"}


register(ToolSpec(
    "create_report",
    "Save a markdown report. Writes to the database (safe, reversible).",
    CreateReportArgs, create_report, risk="write",
))


# ---------------------------------------------------------------- send_email
class SendEmailArgs(BaseModel):
    to: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", description="Recipient email")
    subject: str = Field(..., min_length=3, max_length=200)
    body: str = Field(..., min_length=5, max_length=10000)


def send_email(ctx: ToolContext, a: SendEmailArgs):
    key = _idem_key(ctx.run_id, a.to, a.subject, a.body)
    with ctx.session_factory() as db:
        existing = db.scalar(select(OutboxEmail).where(OutboxEmail.idempotency_key == key))
        if existing:
            return {"email_id": existing.id, "note": "already sent (idempotent)"}
        mail = OutboxEmail(run_id=ctx.run_id, to=a.to, subject=a.subject, body=a.body, idempotency_key=key)
        db.add(mail)
        db.commit()
        # PRODUCTION: call SMTP / SendGrid / SES here. Demo only records to the outbox table.
        return {"email_id": mail.id, "note": "queued in outbox (demo: no real email sent)"}


register(ToolSpec(
    "send_email",
    "Send an email to a person. SENSITIVE: irreversible and external, so a human must approve it.",
    SendEmailArgs, send_email, risk="sensitive",
))


# ---------------------------------------------------------------- calculator
class CalcArgs(BaseModel):
    expression: str = Field(..., max_length=200, description="Arithmetic like (3+5)*2/4")


_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ToolError("exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ToolError("only plain arithmetic is allowed")


def calculator(ctx: ToolContext, a: CalcArgs):
    # WHY ast and not eval(): eval() on model output is remote code execution.
    try:
        return {"expression": a.expression, "result": _eval(ast.parse(a.expression, mode="eval"))}
    except ZeroDivisionError:
        raise ToolError("division by zero")
    except SyntaxError:
        raise ToolError("invalid expression")


register(ToolSpec(
    "calculator", "Safely evaluate an arithmetic expression.",
    CalcArgs, calculator, risk="read",
))


# ---------------------------------------------------------------- current_time
class NoArgs(BaseModel):
    pass


def current_time(ctx: ToolContext, a: NoArgs):
    return {"utc": datetime.now(timezone.utc).isoformat()}


register(ToolSpec("current_time", "Get the current UTC date and time.", NoArgs, current_time, risk="read"))
