"""The LangGraph workflow.

        START --(resume?)--> guard
          |
          v
        agent --(tool calls?)--> guard --(needs approval?)--> END (paused)
          |                        |
          | no tool calls          +--(done)--> agent   (loop)
          v
         END

State   = data flowing through the graph (messages, step counter, status).
Nodes   = functions: `agent` (ask the LLM), `guard` (validate + execute tools).
Edges   = fixed arrows.  Conditional edges = arrows chosen from state at runtime.

Pausing for human approval: `guard` ends the graph with status=awaiting_approval.
The conversation is saved in the DB. When a human decides, the runner re-enters
the graph at `guard` (resume=True). No in-memory state is needed, so a server
restart in the middle of an approval loses nothing.
"""
from __future__ import annotations

import time
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy import select

from ..config import Settings
from ..models import PendingApproval, utcnow
from ..tools import get_tool
from .events import audit, log_event
from .guardrails import execute_tool_call
from .llm import LLM


# Errors that retrying cannot fix (wrong key, bad request...): fail fast instead of burning time.
_PERMANENT_LLM_ERRORS = {"AuthenticationError", "PermissionDeniedError", "BadRequestError", "NotFoundError"}


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    run_id: str
    steps: int
    tokens_in: int
    tokens_out: int
    status: str  # running | awaiting_approval | failed
    resume: bool
    error: str | None


def build_graph(llm: LLM, settings: Settings, session_factory):
    # ------------------------------------------------------------- node: agent
    def agent_node(state: AgentState) -> dict:
        run_id = state["run_id"]
        if state["steps"] >= settings.max_steps:  # bounded execution: no infinite loops
            msg = f"Stopped: reached the maximum of {settings.max_steps} agent steps."
            log_event(session_factory, run_id, "guardrail", "Step limit reached", {"max_steps": settings.max_steps})
            return {"status": "failed", "error": msg, "messages": [AIMessage(content=msg)]}

        used = state["tokens_in"] + state["tokens_out"]
        if used >= settings.max_tokens_per_run:  # cost control: hard token budget per run
            msg = f"Stopped: token budget of {settings.max_tokens_per_run} exceeded ({used} used)."
            log_event(session_factory, run_id, "guardrail", "Token budget exceeded", {"used": used})
            return {"status": "failed", "error": msg, "messages": [AIMessage(content=msg)]}

        t0 = time.perf_counter()
        ai = None
        for attempt in range(settings.llm_max_retries + 1):  # bounded retries with backoff
            try:
                ai = llm.invoke(state["messages"])
                break
            except Exception as e:  # provider outage, rate limit, timeout...
                permanent = type(e).__name__ in _PERMANENT_LLM_ERRORS
                if permanent or attempt == settings.llm_max_retries:
                    err = f"LLM call failed: {type(e).__name__}: {e}"
                    log_event(session_factory, run_id, "tool_error", "LLM call failed", {"error": str(e)[:500]})
                    return {"status": "failed", "error": err}
                log_event(session_factory, run_id, "guardrail", f"LLM call failed, retry {attempt + 1}",
                          {"error": f"{type(e).__name__}: {e}"[:300]})
                time.sleep(settings.llm_retry_backoff_seconds * (2 ** attempt))
        ms = (time.perf_counter() - t0) * 1000
        usage = getattr(ai, "usage_metadata", None) or {}
        t_in, t_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)

        if ai.tool_calls:
            names = ", ".join(c["name"] for c in ai.tool_calls)
            log_event(session_factory, run_id, "llm", f"Model chose tool(s): {names}",
                      {"tool_calls": [{"name": c["name"], "args": c["args"]} for c in ai.tool_calls],
                       "thought": (ai.content if isinstance(ai.content, str) else "")[:500]}, ms)
        else:
            log_event(session_factory, run_id, "llm", "Model produced the final answer",
                      {"preview": str(ai.content)[:300]}, ms)
        return {"messages": [ai], "steps": state["steps"] + 1, "status": "running",
                "tokens_in": state["tokens_in"] + t_in, "tokens_out": state["tokens_out"] + t_out}

    def after_agent(state: AgentState) -> str:
        if state["status"] == "failed":
            return END
        last = state["messages"][-1]
        return "guard" if isinstance(last, AIMessage) and last.tool_calls else END

    # -------------------------------------------------------------- node: guard
    def guard_node(state: AgentState) -> dict:
        run_id = state["run_id"]
        ai = next((m for m in reversed(state["messages"]) if isinstance(m, AIMessage) and m.tool_calls), None)
        if ai is None:
            return {"status": "failed", "error": "guard reached with no tool calls", "resume": False}

        answered = {m.tool_call_id for m in state["messages"] if isinstance(m, ToolMessage)}
        new_msgs: list[ToolMessage] = []

        for call in ai.tool_calls:
            cid, name, args = call["id"], call["name"], call["args"]
            if cid in answered:
                continue
            spec = get_tool(name)

            if spec is not None and spec.requires_approval:
                with session_factory() as db:
                    appr = db.scalar(select(PendingApproval).where(
                        PendingApproval.run_id == run_id, PendingApproval.tool_call_id == cid))
                    if appr is None:
                        appr = PendingApproval(run_id=run_id, tool_call_id=cid, tool_name=name, arguments=args)
                        db.add(appr)
                        db.commit()
                        log_event(session_factory, run_id, "approval", f"Approval required: {name}",
                                  {"approval_id": appr.id, "arguments": args})
                    status = appr.status
                    note = appr.decided_note
                if status == "pending":
                    return {"messages": new_msgs, "status": "awaiting_approval", "resume": False}
                if status == "denied":
                    audit(session_factory, run_id, name, args, "rejected", note)
                    log_event(session_factory, run_id, "approval", f"Human DENIED {name}", {"note": note})
                    new_msgs.append(ToolMessage(
                        content=f"DENIED: a human reviewer rejected this action. {note or ''}".strip(),
                        tool_call_id=cid, name=name))
                    continue
                # approved -> fall through to execution
                audit(session_factory, run_id, name, args, "approved", note)
                log_event(session_factory, run_id, "approval", f"Human APPROVED {name}", {"note": note})

            log_event(session_factory, run_id, "tool_call", f"Running {name}", {"arguments": args})
            out = execute_tool_call(session_factory, settings, run_id, name, args)
            log_event(session_factory, run_id, "tool_result" if out.ok else "tool_error",
                      f"{name} {'succeeded' if out.ok else 'failed'}",
                      {"outcome": out.outcome, "detail": out.detail, "redactions": out.redactions,
                       "result_preview": out.content[:600]},
                      out.duration_ms)
            new_msgs.append(ToolMessage(content=out.content, tool_call_id=cid, name=name))

        return {"messages": new_msgs, "status": "running", "resume": False}

    def after_guard(state: AgentState) -> str:
        return END if state["status"] in ("awaiting_approval", "failed") else "agent"

    def route_start(state: AgentState) -> str:
        return "guard" if state.get("resume") else "agent"

    g = StateGraph(AgentState)
    g.add_node("agent", agent_node)
    g.add_node("guard", guard_node)
    g.add_conditional_edges(START, route_start, {"guard": "guard", "agent": "agent"})
    g.add_conditional_edges("agent", after_agent, {"guard": "guard", END: END})
    g.add_conditional_edges("guard", after_guard, {"agent": "agent", END: END})
    return g.compile()
