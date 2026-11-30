r"""AgentFlow as an MCP server (stdio): lets Claude Desktop, Claude Code, or any MCP client use the
SAME governed tools the web agent uses.

What is exposed?  ONLY tools with risk == "read" from the registry. Write/sensitive tools are never
offered over MCP, because MCP clients have no approval step in AgentFlow. Every call still goes through
execute_tool_call(), so it gets argument validation, timeout, PII redaction, truncation and an audit
record (run id "mcp").

Install:   pip install -r requirements-mcp.txt
Run:       python mcp_server.py
Claude Code:   claude mcp add agentflow -- <path-to>\.venv\Scripts\python.exe <path-to>\backend\mcp_server.py
Claude Desktop (claude_desktop_config.json):
  {"mcpServers": {"agentflow": {"command": "<path-to>\\\\.venv\\\\Scripts\\\\python.exe",
                                "args": ["<path-to>\\\\backend\\\\mcp_server.py"]}}}
"""
import asyncio
import json

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from app.agent.guardrails import execute_tool_call
from app.config import get_settings
from app.database import SessionLocal, init_db
from app.seed import seed_if_empty
from app.tools import all_tools

settings = get_settings()
server = Server("agentflow")
MCP_RUN_ID = "mcp"


def exposed_tools():
    return [t for t in all_tools() if t.risk == "read"]


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [types.Tool(name=t.name, description=t.description, inputSchema=t.args_model.model_json_schema())
            for t in exposed_tools()]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    if name not in {t.name for t in exposed_tools()}:
        return [types.TextContent(type="text", text=f"ERROR: tool '{name}' is not available over MCP.")]
    out = await asyncio.to_thread(execute_tool_call, SessionLocal, settings, MCP_RUN_ID, name, arguments or {})
    return [types.TextContent(type="text", text=out.content)]


async def main() -> None:
    init_db()
    if settings.seed_demo_data:
        seed_if_empty(SessionLocal)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
