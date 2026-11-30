import time

import pytest
from pydantic import BaseModel

from app.agent.guardrails import execute_tool_call
from app.config import Settings
from app.database import SessionLocal
from app.tools import ToolSpec, ToolTransientError
from app.tools.registry import _REGISTRY, register

S = Settings(tool_timeout_seconds=0.3, tool_max_retries=2)


class Empty(BaseModel):
    pass


@pytest.fixture(autouse=True)
def _db(client):  # ensures tables exist (audit writes)
    yield


def test_flaky_tool_is_retried_then_succeeds():
    calls = {"n": 0}

    def flaky(ctx, a):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ToolTransientError("503")
        return {"ok": True}

    register(ToolSpec("flaky", "x", Empty, flaky))
    out = execute_tool_call(SessionLocal, S, "r1", "flaky", {})
    _REGISTRY.pop("flaky")
    assert out.ok and calls["n"] == 3


def test_tool_that_always_fails_gives_up():
    register(ToolSpec("down", "x", Empty, lambda c, a: (_ for _ in ()).throw(ToolTransientError("down"))))
    out = execute_tool_call(SessionLocal, S, "r2", "down", {})
    _REGISTRY.pop("down")
    assert not out.ok and "failed after 3 attempts" in out.content


def test_slow_tool_times_out():
    register(ToolSpec("slow", "x", Empty, lambda c, a: time.sleep(2)))
    out = execute_tool_call(SessionLocal, Settings(tool_timeout_seconds=0.2, tool_max_retries=0), "r3", "slow", {})
    _REGISTRY.pop("slow")
    assert not out.ok and "timed out" in out.detail


def test_crash_does_not_leak_internals():
    register(ToolSpec("boom", "x", Empty, lambda c, a: 1 / 0))
    out = execute_tool_call(SessionLocal, S, "r4", "boom", {})
    _REGISTRY.pop("boom")
    assert out.content == "ERROR: the tool crashed unexpectedly."


def test_calculator_blocks_code_execution():
    out = execute_tool_call(SessionLocal, S, "r5", "calculator", {"expression": "__import__('os').system('id')"})
    assert not out.ok
    assert execute_tool_call(SessionLocal, S, "r5", "calculator", {"expression": "2**3+1"}).ok


def test_create_report_is_idempotent():
    args = {"title": "Same report", "body_markdown": "identical body content"}
    a = execute_tool_call(SessionLocal, S, "r6", "create_report", args)
    b = execute_tool_call(SessionLocal, S, "r6", "create_report", args)
    assert a.ok and b.ok and "idempotent" in b.content
