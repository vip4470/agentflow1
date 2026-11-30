"""Starts the MCP server as a real subprocess and talks to it with the official MCP client."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

BACKEND = str(Path(__file__).resolve().parents[1])


async def _session_test():
    env = {**os.environ, "AGENTFLOW_DATABASE_URL": f"sqlite:///{tempfile.mkdtemp()}/mcp.db"}
    params = StdioServerParameters(command=sys.executable, args=[f"{BACKEND}/mcp_server.py"], cwd=BACKEND, env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = {t.name: t for t in (await s.list_tools()).tools}
            res = await s.call_tool("complaint_stats", {"days": 30})
            bad = await s.call_tool("fetch_complaints", {"days": 9999})
            evil = await s.call_tool("calculator", {"expression": "__import__('os').system('id')"})
            blocked = await s.call_tool("send_email", {"to": "a@b.co", "subject": "hello", "body": "hello there"})
            return tools, res, bad, evil, blocked


def test_mcp_exposes_only_read_tools_and_governs_calls():
    tools, res, bad, evil, blocked = asyncio.run(_session_test())
    assert {"fetch_complaints", "complaint_stats", "calculator", "current_time"} <= set(tools)
    assert "send_email" not in tools and "create_report" not in tools  # write/sensitive never exposed
    assert json.loads(res.content[0].text)["total"] > 0
    assert "9999" in bad.content[0].text  # out-of-range args rejected (schema + Pydantic)
    assert "plain arithmetic" in evil.content[0].text  # the AST guard applies over MCP too
    assert "not available over MCP" in blocked.content[0].text
