from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RunCreate(BaseModel):
    task: str = Field(..., min_length=5, max_length=2000)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    title: str
    data: dict[str, Any]
    duration_ms: float | None
    created_at: datetime


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    run_id: str
    tool_name: str
    arguments: dict[str, Any]
    status: str
    decided_note: str | None
    created_at: datetime
    decided_at: datetime | None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    run_id: str
    title: str
    body_markdown: str
    created_at: datetime


class EmailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    run_id: str
    to: str
    subject: str
    body: str
    created_at: datetime


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    task: str
    status: str
    steps: int
    input_tokens: int = 0
    output_tokens: int = 0
    schedule_id: str | None = None
    created_at: datetime
    updated_at: datetime


class RunDetail(RunSummary):
    final_answer: str | None
    error: str | None
    events: list[EventOut]
    approvals: list[ApprovalOut]
    reports: list[ReportOut]
    emails: list[EmailOut]


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=500)


class ToolOut(BaseModel):
    name: str
    description: str
    risk: str
    requires_approval: bool
    parameters: dict[str, Any]


class ComplaintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer: str
    category: str
    severity: str
    text: str
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    run_id: str
    tool_name: str
    arguments: dict[str, Any]
    outcome: str
    detail: str | None
    created_at: datetime


class ScheduleIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    task: str = Field(..., min_length=5, max_length=2000)
    interval_minutes: int = Field(1440, ge=1, le=60 * 24 * 30)
    enabled: bool = True


class SchedulePatch(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    task: str | None = Field(None, min_length=5, max_length=2000)
    interval_minutes: int | None = Field(None, ge=1, le=60 * 24 * 30)
    enabled: bool | None = None


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    task: str
    interval_minutes: int
    enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_run_id: str | None
    last_status: str | None
    consecutive_failures: int


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    level: str
    title: str
    detail: str | None
    run_id: str | None
    created_at: datetime
