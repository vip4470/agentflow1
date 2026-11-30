"""LLM adapters. The graph only needs one method: invoke(messages) -> AIMessage.

Two implementations:
  * MockLLM  - deterministic, offline, no API key. Perfect for demos and tests.
  * real     - any OpenAI-compatible chat model with native tool calling,
               created through LangChain (OpenAI, Groq, Ollama, LM Studio, ...).

WHY an adapter: swapping providers (or mocking in tests) never touches the graph.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from ..config import Settings
from ..tools import all_tools


class LLM(Protocol):
    def invoke(self, messages: list[BaseMessage]) -> AIMessage: ...


SYSTEM_PROMPT = """You are AgentFlow, a careful business-automation agent.
You complete the user's task by calling the provided tools, one or more at a time,
and reading their results before deciding what to do next.

Rules:
- Only use the provided tools. Never invent data; base every number on tool results.
- Prefer read tools first, then write tools. Sensitive tools (like send_email) will be
  reviewed by a human; if a call is DENIED, do not retry it - explain what was skipped.
- If a tool returns an ERROR, you may fix the arguments and try once more, or explain.
- When the task is done, reply with a concise final answer in markdown (no tool call)."""


# ------------------------------------------------------------------ real model
def _structured_tools() -> list[StructuredTool]:
    # These objects are only used to tell the model each tool's name/description/schema.
    # The application (guardrails.py) - NOT LangChain - validates and executes calls.
    return [
        StructuredTool.from_function(
            func=lambda **kw: "", name=t.name, description=t.description, args_schema=t.args_model
        )
        for t in all_tools()
    ]


class RealLLM:
    def __init__(self, settings: Settings):
        from langchain_openai import ChatOpenAI  # imported lazily: mock mode needs no key

        kwargs = {"model": settings.llm_model, "temperature": 0, "timeout": 60, "max_retries": 0}  # retries are handled once, in the graph
        if settings.llm_api_key:
            kwargs["api_key"] = settings.llm_api_key
        elif settings.llm_base_url:
            kwargs["api_key"] = "not-needed"  # local servers (Ollama) ignore the key
        if settings.llm_base_url:
            kwargs["base_url"] = settings.llm_base_url
        self._model = ChatOpenAI(**kwargs).bind_tools(_structured_tools())

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        return self._model.invoke(messages)


# ------------------------------------------------------------------ mock model
def _usage(messages, out_text: str) -> dict:
    # The mock has no real tokenizer: ~4 characters per token is the usual rule of thumb.
    n_in = sum(len(str(m.content)) for m in messages) // 4 + 1
    n_out = len(out_text) // 4 + 1
    return {"input_tokens": n_in, "output_tokens": n_out, "total_tokens": n_in + n_out}


def _call(name: str, args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:10]}",
                                              "type": "tool_call"}])


class MockLLM:
    """A scripted 'planner' that behaves like a model doing tool calling.

    It reads the conversation, notices which tool results it already has, and
    proposes the next step - exactly the loop a real model performs.
    """

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        ai = self._plan(messages)
        out = json.dumps(ai.tool_calls) if ai.tool_calls else str(ai.content)
        ai.usage_metadata = _usage(messages, out)  # so token accounting works offline too
        return ai

    def _plan(self, messages: list[BaseMessage]) -> AIMessage:
        task = next((m.content for m in messages if isinstance(m, HumanMessage)), "")
        t = task.lower()
        results: dict[str, str] = {}
        called: set[str] = set()
        for m in messages:
            if isinstance(m, AIMessage):
                called.update(c["name"] for c in m.tool_calls)
            elif isinstance(m, ToolMessage):
                results[m.name or ""] = m.content if isinstance(m.content, str) else str(m.content)

        def data(name: str):
            try:
                return json.loads(results[name])
            except Exception:
                return None

        # ---- calculator tasks
        calc = re.search(r"(?:calculate|compute|what is)\s+([\d\s+\-*/().%^]+)", t)
        if calc and "complaint" not in t:
            if "calculator" not in called:
                return _call("calculator", {"expression": calc.group(1).strip().replace("^", "**")})
            d = data("calculator")
            if d:
                return AIMessage(content=f"The result of `{d['expression']}` is **{d['result']}**.")
            return AIMessage(content=f"I could not compute that: {results.get('calculator', 'unknown error')}")

        # ---- complaints workflow
        if "complaint" in t or "report" in t:
            days = 7
            if m := re.search(r"(\d+)\s*day", t):
                days = max(1, min(90, int(m.group(1))))
            elif "month" in t:
                days = 30
            elif "today" in t or "24 hours" in t:
                days = 1
            sev = "critical" if "critical" in t or "urgent" in t else None

            if "fetch_complaints" not in called:
                args = {"days": days, "limit": 25}
                if sev:
                    args["severity"] = sev
                return _call("fetch_complaints", args)
            if "complaint_stats" not in called:
                return _call("complaint_stats", {"days": days})

            stats, fetched = data("complaint_stats"), data("fetch_complaints")
            if stats is None or fetched is None:
                return AIMessage(content="I could not retrieve the complaint data, so no report was created.\n\n"
                                         f"Last tool output: `{results.get('complaint_stats') or results.get('fetch_complaints')}`")

            title = f"Customer complaints report - last {days} days"
            body = self._report(stats, fetched, days)
            if "create_report" not in called:
                return _call("create_report", {"title": title, "body_markdown": body})

            wants_email = "email" in t or "send" in t or "mail" in t
            if wants_email and "send_email" not in called:
                to = (re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+", task) or [None])[0] or "manager@example.com"
                return _call("send_email", {"to": to, "subject": title,
                                            "body": self._email(stats, days)})

            note = ""
            if wants_email and results.get("send_email", "").startswith("DENIED"):
                note = "\n\n> The email was **not sent** because a human reviewer denied it."
            elif wants_email and results.get("send_email", "").startswith("ERROR"):
                note = "\n\n> The email could not be sent: " + results["send_email"]
            elif wants_email:
                note = "\n\n> The summary email was approved and queued."
            return AIMessage(content=f"## {title}\n\n{body}{note}")

        return AIMessage(content=(
            "I'm the offline demo agent, so I only know two tasks: **complaint reports** "
            "(e.g. *Find the most critical customer complaints from the last 7 days and prepare a report, "
            "then email it to boss@example.com*) and **arithmetic** (e.g. *calculate (12+8)*3*). "
            "Set `AGENTFLOW_LLM_PROVIDER=openai` with an API key to use a real model for any task."))

    @staticmethod
    def _report(stats: dict, fetched: dict, days: int) -> str:
        sev = stats["by_severity"]
        lines = [
            f"**Period:** last {days} days  ",
            f"**Total complaints:** {stats['total']}  ",
            f"**Critical:** {sev['critical']} | **Major:** {sev['major']} | **Minor:** {sev['minor']}  ",
            f"**Most recurring issue:** {stats['recurring_issue']} ({stats['recurring_issue_count']} complaints)",
            "", "### By category",
        ]
        lines += [f"- {k}: {v}" for k, v in stats["by_category"].items()]
        top = [c for c in fetched["complaints"] if c["severity"] == "critical"][:5] or fetched["complaints"][:5]
        lines += ["", "### Top complaints"]
        lines += [f"- **[{c['severity']}]** #{c['id']} {c['customer']} ({c['category']}): {c['text']}" for c in top]
        return "\n".join(lines)

    @staticmethod
    def _email(stats: dict, days: int) -> str:
        sev = stats["by_severity"]
        return (f"Hello,\n\nIn the last {days} days we received {stats['total']} complaints "
                f"({sev['critical']} critical, {sev['major']} major, {sev['minor']} minor). "
                f"The most recurring issue is {stats['recurring_issue']}.\n\nFull report is saved in AgentFlow.\n")


def get_llm(settings: Settings) -> LLM:
    if settings.llm_provider == "mock":
        return MockLLM()
    return RealLLM(settings)
