"""Runs the graph for one Run row and persists the outcome.

start_run()  -> new task
resume_run() -> continue after a human approved/denied a sensitive tool call
Both are plain sync functions executed by FastAPI's BackgroundTasks thread pool.
"""
from __future__ import annotations

import logging

from langchain_core.messages import (AIMessage, HumanMessage, SystemMessage, messages_from_dict,
                                     messages_to_dict)

from ..alerts import send_alert
from ..config import Settings, get_settings
from ..database import SessionLocal
from ..models import Run
from .events import log_event
from .graph import build_graph
from .llm import SYSTEM_PROMPT, LLM, get_llm

log = logging.getLogger("agentflow")
_llm_cache: LLM | None = None


def _llm(settings: Settings) -> LLM:
    global _llm_cache
    if _llm_cache is None:
        _llm_cache = get_llm(settings)
    return _llm_cache


def set_llm_for_tests(llm: LLM | None) -> None:
    global _llm_cache
    _llm_cache = llm


def _execute(run_id: str, resume: bool, session_factory=SessionLocal, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    with session_factory() as db:
        run = db.get(Run, run_id)
        if run is None:
            return
        if resume:
            messages = messages_from_dict(run.messages_json)
            steps, t_in, t_out = run.steps, run.input_tokens, run.output_tokens
        else:
            messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=run.task)]
            steps, t_in, t_out = 0, 0, 0
        run.status = "running"
        db.commit()

    try:
        graph = build_graph(_llm(settings), settings, session_factory)
        final = graph.invoke(
            {"messages": messages, "run_id": run_id, "steps": steps, "tokens_in": t_in, "tokens_out": t_out,
             "status": "running",
             "resume": resume, "error": None},
            config={"recursion_limit": settings.max_steps * 2 + 6},
        )
        status, error = final["status"], final.get("error")
        msgs = final["messages"]
        answer = None
        if status == "running":  # graph ended normally with a message that has no tool calls
            last = msgs[-1]
            if isinstance(last, AIMessage) and not last.tool_calls:
                status, answer = "completed", last.content if isinstance(last.content, str) else str(last.content)
            else:
                status, error = "failed", "Run ended unexpectedly"
        elif status == "failed" and msgs and isinstance(msgs[-1], AIMessage):
            answer = msgs[-1].content if isinstance(msgs[-1].content, str) else None

        with session_factory() as db:
            run = db.get(Run, run_id)
            if run.status == "failed" and (run.error or "").startswith("Watchdog"):
                return  # the watchdog already declared this run dead; a zombie thread must not resurrect it
            run.messages_json = messages_to_dict(msgs)
            run.steps = final["steps"]
            run.input_tokens, run.output_tokens = final["tokens_in"], final["tokens_out"]
            run.status, run.error, run.final_answer = status, error, answer
            db.commit()
        log_event(session_factory, run_id, "info", f"Run {status}", {"steps": final["steps"], "error": error})
        if status == "failed":
            send_alert(session_factory, settings, "error", "Run failed", error or "", run_id)
        elif status == "awaiting_approval":
            send_alert(session_factory, settings, "info", "Approval needed", f"Run {run_id} is waiting for a human", run_id)
    except Exception as e:  # last-resort safety net: a run must never stay "running" forever
        log.exception("run %s crashed", run_id)
        with session_factory() as db:
            run = db.get(Run, run_id)
            if run is not None:  # (it may have been deleted while running)
                run.status, run.error = "failed", f"{type(e).__name__}: {e}"
                db.commit()
        log_event(session_factory, run_id, "tool_error", "Run crashed", {"error": str(e)[:500]})
        send_alert(session_factory, settings, "error", "Run crashed", f"{type(e).__name__}: {e}", run_id)


def start_run(run_id: str, **kw) -> None:
    _execute(run_id, resume=False, **kw)


def resume_run(run_id: str, **kw) -> None:
    _execute(run_id, resume=True, **kw)
