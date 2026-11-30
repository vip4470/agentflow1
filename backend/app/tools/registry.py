"""Tool registry = the ALLOWLIST. The LLM can only ever ask for tools listed here.

Each tool declares:
  - a Pydantic args model  -> arguments are validated before anything runs
  - a risk level           -> read | write | sensitive
                              (sensitive tools need human approval)
WHY: the model *proposes*, the application *decides*. This file is where we
define what the application is willing to do at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel

Risk = Literal["read", "write", "sensitive"]


class ToolTransientError(Exception):
    """Raise for temporary failures (timeouts, 503s). The executor retries these."""


class ToolError(Exception):
    """Raise for permanent, expected failures. Message is shown to the LLM."""


@dataclass
class ToolContext:
    run_id: str
    session_factory: Callable[[], Any]


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[[ToolContext, BaseModel], Any]
    risk: Risk = "read"

    @property
    def requires_approval(self) -> bool:
        return self.risk == "sensitive"


_REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    _REGISTRY[spec.name] = spec
    return spec


def get_tool(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


def all_tools() -> list[ToolSpec]:
    return list(_REGISTRY.values())
