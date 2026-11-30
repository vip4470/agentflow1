"""Application-level guardrails: the model proposes, THIS file disposes.

Order of checks for every tool call the model requests:
  1. Is the tool on the allowlist?          (unknown tool -> rejected)
  2. Are the arguments valid per schema?    (Pydantic -> rejected with a clear error)
  3. Does it need human approval?           (handled by the graph before we get here)
  4. Execute with timeout + bounded retries (transient errors only)
  5. Redact PII, then truncate output (data minimisation, protects the context window)
  6. Write an audit record either way.

The model never sees a raw stack trace - only a short, safe error string.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

from pydantic import ValidationError

from ..config import Settings
from ..redact import redact_text
from ..tools import ToolContext, ToolError, ToolTransientError, get_tool
from .events import audit

MAX_RESULT_CHARS = 8000
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")


@dataclass
class ToolOutcome:
    content: str  # string handed back to the model as a ToolMessage
    ok: bool
    outcome: str  # executed | rejected | failed
    duration_ms: float
    detail: str | None = None
    redactions: int = 0


def _short_validation_error(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:5]:
        loc = ".".join(str(x) for x in err["loc"]) or "arguments"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def execute_tool_call(session_factory, settings: Settings, run_id: str, name: str, raw_args: dict) -> ToolOutcome:
    t0 = time.perf_counter()

    def done(content, ok, outcome, detail=None) -> ToolOutcome:
        ms = (time.perf_counter() - t0) * 1000
        audit(session_factory, run_id, name, raw_args if isinstance(raw_args, dict) else {}, outcome, detail)
        return ToolOutcome(content, ok, outcome, ms, detail)

    spec = get_tool(name)
    if spec is None:  # 1. allowlist
        return done(f"ERROR: unknown tool '{name}'. Available tools are fixed by the application.",
                    False, "rejected", "unknown tool")

    try:  # 2. schema validation
        args = spec.args_model.model_validate(raw_args or {})
    except ValidationError as e:
        msg = _short_validation_error(e)
        return done(f"ERROR: invalid arguments for {name}: {msg}", False, "rejected", msg)

    ctx = ToolContext(run_id=run_id, session_factory=session_factory)
    last_err = ""
    for attempt in range(settings.tool_max_retries + 1):  # 4. timeout + bounded retries
        try:
            fut = _pool.submit(spec.func, ctx, args)
            result = fut.result(timeout=settings.tool_timeout_seconds)
            text = json.dumps(result, default=str)
            redactions = 0
            if settings.redact_pii:  # 5a. remove personal data BEFORE the model sees it
                text, counts = redact_text(text)
                redactions = sum(counts.values())
            if len(text) > MAX_RESULT_CHARS:  # 5b. truncate
                text = text[:MAX_RESULT_CHARS] + '..."[truncated]"'
            out = done(text, True, "executed", f"redacted {redactions} item(s)" if redactions else None)
            out.redactions = redactions
            return out
        except FutureTimeout:
            # NOTE: Python cannot kill a running thread; production systems run risky tools
            # in subprocesses/queues. We stop *waiting* and report the timeout.
            last_err = f"timed out after {settings.tool_timeout_seconds}s"
        except ToolTransientError as e:
            last_err = f"temporary failure: {e}"
        except ToolError as e:
            return done(f"ERROR: {e}", False, "failed", str(e))  # permanent: no retry
        except Exception as e:  # never leak internals to the model
            return done("ERROR: the tool crashed unexpectedly.", False, "failed", f"{type(e).__name__}: {e}")
        time.sleep(min(0.2 * (2 ** attempt), 2.0))

    return done(f"ERROR: {name} failed after {settings.tool_max_retries + 1} attempts ({last_err}).",
                False, "failed", last_err)
