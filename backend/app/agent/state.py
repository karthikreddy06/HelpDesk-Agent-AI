"""LangGraph state for the reusable helpdesk chat pipeline."""
from __future__ import annotations

from typing import TypedDict


class AgentState(TypedDict, total=False):
    session_id: str
    employee_id: str
    message: str
    confirmed: bool
    pending_ticket: dict
    intent: str
    route: str
    target_id: str
    ticket_id: str
    ticket_draft: dict
    tool_plans: list[dict]
    tool_results: list[dict]
    retrieved_docs: list[dict]
    citations: list[dict]
    guard_flags: dict
    trace: list[dict]
    answer: str
    refusal: str | None
    refusal_reason: str
    clarification_question: str
    awaiting_confirmation: bool
    status: str
    error: dict
