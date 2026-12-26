"""Real MCP client used by LangGraph; no direct employee DB access.

The official MCP transports carry requests to the existing FastMCP server.
LangChain MCP adapters perform tool discovery and expose the same allowlist
boundary. The server binds the demo identity from the subprocess environment;
tool arguments never contain requesting_id or role.
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langchain_mcp_adapters.client import load_mcp_tools
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.exceptions import McpError

from app.config import Settings, get_settings
from app.security.validation import (
    validate_employee_id,
    validate_tool_plans,
)


class MCPClientError(RuntimeError):
    pass


def _payload(result) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        return structured
    texts = [
        getattr(content, "text", "")
        for content in getattr(result, "content", [])
        if getattr(content, "type", None) == "text"
    ]
    if not texts:
        return None
    try:
        return json.loads(texts[0])
    except (TypeError, ValueError):
        return texts[0]


class MCPClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.backend_dir = Path(__file__).resolve().parents[2]

    def _check_remote_identity(self, employee_id: str) -> None:
        if self.settings.auth_mode == "employee" and self.settings.mcp_transport != "stdio":
            raise MCPClientError("Authenticated MCP requires trusted stdio transport.")
        if self.settings.mcp_transport != "stdio" and employee_id != self.settings.demo_employee_id:
            raise MCPClientError(
                "The remote MCP server is bound to a different demo identity."
            )

    @asynccontextmanager
    async def session(self, employee_id: str):
        if not validate_employee_id(employee_id):
            raise MCPClientError("Invalid server-bound demo identity.")
        self._check_remote_identity(employee_id)
        transport = self.settings.mcp_transport
        if transport == "stdio":
            # Pass only required variables, never LLM keys or unrelated secrets.
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": os.environ.get("HOME", ""),
                "PYTHONPATH": str(self.backend_dir),
                "POSTGRES_DSN": self.settings.postgres_dsn,
                "APP_ENV": self.settings.app_env,
                "DEMO_EMPLOYEE_ID": employee_id,
                "AUTH_MODE": self.settings.auth_mode,
                "MCP_TRUSTED_IDENTITY": "1" if self.settings.auth_mode == "employee" else "0",
                "MCP_BOUND_EMPLOYEE_ID": employee_id if self.settings.auth_mode == "employee" else "",
                "MCP_TRANSPORT": "stdio",
                "LOG_LEVEL": "WARNING",
            }
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "app.mcp.server"],
                env=env,
                cwd=str(self.backend_dir),
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
            return
        if transport == "sse":
            async with sse_client(
                self.settings.mcp_url,
                timeout=self.settings.mcp_timeout,
                sse_read_timeout=self.settings.mcp_timeout,
            ) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                yield session
            return
        if transport == "streamable-http":
            from mcp.client.streamable_http import streamable_http_client

            async with streamable_http_client(
                self.settings.mcp_url,
                timeout=self.settings.mcp_timeout,
            ) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                yield session
            return
        raise MCPClientError("Unsupported MCP transport.")

    async def list_tools(self, employee_id: str) -> list[str]:
        async with self.session(employee_id) as session:
            tools = await load_mcp_tools(session, handle_tool_errors=False)
            return [tool.name for tool in tools]

    async def call_tools(self, employee_id: str, plans: list[dict]) -> list[dict]:
        """Execute allowlisted plans and normalize transport exception groups."""
        try:
            return await self._call_tools(employee_id, plans)
        except ExceptionGroup as group:
            safe = self._find_safe_error(group)
            if safe is not None:
                raise safe from None
            raise MCPClientError("The MCP tool request failed.") from None

    @staticmethod
    def _find_safe_error(exc: BaseException) -> MCPClientError | None:
        if isinstance(exc, MCPClientError):
            return exc
        if isinstance(exc, BaseExceptionGroup):
            for child in exc.exceptions:
                safe = MCPClient._find_safe_error(child)
                if safe is not None:
                    return safe
        return None

    async def _call_tools(self, employee_id: str, plans: list[dict]) -> list[dict]:
        """Execute only allowlisted plans through a real MCP session."""
        validate_tool_plans(plans)
        results: list[dict] = []
        async with self.session(employee_id) as session:
            discovered = await load_mcp_tools(session, handle_tool_errors=False)
            available = {tool.name for tool in discovered}
            for plan in plans:
                name = plan["name"]
                if name not in available:
                    raise MCPClientError("The requested MCP tool is unavailable.")
                try:
                    result = await session.call_tool(name, plan["args"])
                except McpError as exc:
                    if "Not authorized" in exc.error.message:
                        raise MCPClientError(
                            "Not authorized to access that employee's records."
                        ) from None
                    raise MCPClientError("The MCP tool rejected the request.") from None
                except Exception:
                    raise MCPClientError("The MCP tool request failed.") from None
                if getattr(result, "isError", False):
                    message = " ".join(
                        getattr(content, "text", "")
                        for content in getattr(result, "content", [])
                    )
                    if "Not authorized" in message:
                        raise MCPClientError("Not authorized to access that employee's records.")
                    raise MCPClientError("The MCP tool rejected the request.")
                results.append({"tool": name, "data": _payload(result)})
        return results
