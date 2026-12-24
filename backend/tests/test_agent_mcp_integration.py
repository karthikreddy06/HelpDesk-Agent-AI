"""Real PostgreSQL + FastMCP + LangGraph integration (no mocked MCP)."""
from __future__ import annotations

import uuid

import pytest
from app.agent.graph import HelpdeskGraph
from app.config import Settings
from app.mcp.client import MCPClient, MCPClientError


class NoRAG:
    def retrieve(self, query):
        return []


class NoLLM:
    def grounded_answer(self, *args):
        raise AssertionError("Employee/ticket answers must not require an LLM")


def _graph(app_dsn: str) -> tuple[HelpdeskGraph, MCPClient]:
    settings = Settings(
        postgres_dsn=app_dsn,
        demo_employee_id="E102",
        mcp_transport="stdio",
    )
    client = MCPClient(settings)
    return HelpdeskGraph(rag=NoRAG(), llm=NoLLM(), mcp_client=client), client


def _initial(message: str, session_id: str, **overrides) -> dict:
    state = {
        "session_id": session_id,
        "employee_id": "E102",
        "message": message,
        "trace": [],
    }
    state.update(overrides)
    return state


@pytest.mark.integration
@pytest.mark.asyncio
async def test_graph_real_mcp_employee_authorization_and_ticket_flow(app_dsn):
    graph, client = _graph(app_dsn)
    session_id = str(uuid.uuid4())

    employee = await graph.ainvoke(
        _initial("How many leave days do I have left?", session_id)
    )
    assert employee["status"] == "completed"
    assert "annual leave" in employee["answer"]
    assert employee["tool_results"][0]["data"][0]["employee_id"] == "E102"

    denied = await graph.ainvoke(
        _initial("What is E103's leave balance?", session_id)
    )
    assert denied["status"] == "failed"
    assert "Not authorized" in denied["answer"]

    subject = f"Phase 2 test ticket {uuid.uuid4().hex}"
    message = f"Create a ticket: {subject}"
    pending = await graph.ainvoke(_initial(message, session_id))
    assert pending["status"] == "awaiting_confirmation"
    assert pending["pending_ticket"]["subject"] == subject

    created = await graph.ainvoke(
        _initial("yes", session_id, pending_ticket=pending["pending_ticket"])
    )
    assert created["status"] == "completed"
    ticket = created["tool_results"][0]["data"]
    assert ticket["employee_id"] == "E102"
    assert ticket["duplicate"] is False

    status = await client.call_tools(
        "E102",
        [{"name": "get_ticket_status", "args": {"ticket_id": ticket["ticket_id"]}}],
    )
    assert status[0]["data"]["status"] == "open"

    graph_status = await graph.ainvoke(
        _initial(f"What is the status of ticket {ticket['ticket_id']}?", session_id)
    )
    assert graph_status["status"] == "completed"
    assert graph_status["intent"] == "ticket_status"
    assert "is open" in graph_status["answer"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_stdio_client_preserves_production_fail_closed(app_dsn):
    settings = Settings(
        postgres_dsn=app_dsn,
        app_env="production",
        demo_employee_id="E102",
        mcp_transport="stdio",
    )
    client = MCPClient(settings)
    with pytest.raises(MCPClientError):
        await client.call_tools(
            "E102",
            [{"name": "get_leave_balance", "args": {"target_id": "E102"}}],
        )
