"""Genuine FastMCP client<->server communication over official transports.

Launches the real server as a subprocess and connects with the official `mcp`
client. Verifies discovery, identity binding, authorization, and tickets
end-to-end without mocks.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

BACKEND = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "get_leave_balance",
    "get_leave_request_status",
    "get_assigned_it_assets",
    "get_ticket_status",
    "create_ticket",
}


def _params(app_dsn: str, employee_id: str = "E102") -> StdioServerParameters:
    env = dict(os.environ)
    env["POSTGRES_DSN"] = app_dsn
    env["DEMO_EMPLOYEE_ID"] = employee_id
    env["MCP_TRANSPORT"] = "stdio"
    env["PYTHONPATH"] = str(BACKEND)
    env["LOG_LEVEL"] = "WARNING"
    return StdioServerParameters(
        command=sys.executable, args=["-m", "app.mcp.server"], env=env
    )


async def _with_session(app_dsn, coro, employee_id: str = "E102"):
    params = _params(app_dsn, employee_id)
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await coro(session)


def _payload(res):
    """Read FastMCP structured output (or its text fallback)."""
    structured = res.structuredContent
    if structured is not None:
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        return structured
    return json.loads(res.content[0].text)


def test_mcp_tool_discovery(app_dsn):
    res = asyncio.run(_with_session(app_dsn, lambda s: s.list_tools()))
    names = {t.name for t in res.tools}
    assert EXPECTED_TOOLS == names
    # No caller-supplied identity or unrestricted SQL tool is exposed.
    assert all("requesting_id" not in t.inputSchema.get("properties", {}) for t in res.tools)
    assert "execute_sql" not in names


def test_mcp_e102_leave_balance(app_dsn):
    async def call(s):
        return await s.call_tool("get_leave_balance", {"target_id": "E102"})

    res = asyncio.run(_with_session(app_dsn, call))
    assert res.isError is False
    data = _payload(res)
    assert len(data) == 3
    assert all(b["employee_id"] == "E102" for b in data)


def test_mcp_cross_employee_denied(app_dsn):
    async def call(s):
        return await s.call_tool("get_leave_balance", {"target_id": "E103"})

    res = asyncio.run(_with_session(app_dsn, call))
    assert res.isError is True
    assert "Not authorized" in res.content[0].text


def test_mcp_rejects_caller_identity_field(app_dsn):
    async def call(s):
        return await s.call_tool(
            "get_leave_balance",
            {"requesting_id": "E101", "target_id": "E102"},
        )

    res = asyncio.run(_with_session(app_dsn, call))
    assert res.isError is True


def test_mcp_hr_identity_is_resolved_server_side(app_dsn):
    async def call(s):
        return await s.call_tool("get_leave_balance", {"target_id": "E102"})

    res = asyncio.run(_with_session(app_dsn, call, employee_id="E101"))
    assert res.isError is False
    assert len(_payload(res)) == 3


def test_mcp_create_ticket_and_duplicate(app_dsn):
    key = f"idem-mcp-{uuid.uuid4().hex}"

    async def call(s):
        first = await s.call_tool(
            "create_ticket",
            {
                "subject": "MCP test ticket",
                "description": "Created via MCP client",
                "idempotency_key": key,
            },
        )
        second = await s.call_tool(
            "create_ticket",
            {
                "subject": "MCP test ticket edited",
                "description": "Retry must not duplicate",
                "idempotency_key": key,
            },
        )
        return first, second

    first, second = asyncio.run(_with_session(app_dsn, call))
    assert first.isError is False
    assert second.isError is False
    first_data = _payload(first)
    second_data = _payload(second)
    assert first_data["ticket_id"].startswith("TK-")
    assert first_data["employee_id"] == "E102"
    assert first_data["duplicate"] is False
    assert second_data["ticket_id"] == first_data["ticket_id"]
    assert second_data["duplicate"] is True


def test_mcp_assets_and_ticket_status(app_dsn):
    key = f"idem-status-mcp-{uuid.uuid4().hex}"

    async def call(s):
        assets = await s.call_tool("get_assigned_it_assets", {"target_id": "E102"})
        created = await s.call_tool(
            "create_ticket",
            {
                "subject": "MCP status ticket",
                "description": "Status round trip",
                "idempotency_key": key,
            },
        )
        ticket_id = _payload(created)["ticket_id"]
        status = await s.call_tool("get_ticket_status", {"ticket_id": ticket_id})
        return assets, status

    assets, status = asyncio.run(_with_session(app_dsn, call))
    assert assets.isError is False
    assert status.isError is False
    assert len(_payload(assets)) >= 1
    assert _payload(status)["status"] == "open"


def test_mcp_db_failure_is_sanitized():
    bad_dsn = "postgresql://helpdesk_app:wrong@127.0.0.1:1/postgres?connect_timeout=1"

    async def call(s):
        return await s.call_tool("get_leave_balance", {"target_id": "E102"})

    res = asyncio.run(_with_session(bad_dsn, call))
    assert res.isError is True
    message = res.content[0].text.lower()
    assert "database error" in message
    assert "password" not in message
    assert "fatal" not in message


def test_mcp_invalid_identifier_is_rejected_safely(app_dsn):
    async def call(s):
        return await s.call_tool(
            "get_leave_balance", {"target_id": "E102'; DROP TABLE employees;--"}
        )

    res = asyncio.run(_with_session(app_dsn, call))
    assert res.isError is True
    message = res.content[0].text
    assert "DROP TABLE" not in message
    assert "psycopg" not in message.lower()
