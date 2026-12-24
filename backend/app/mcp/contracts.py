"""Typed input/output contracts for the scoped MCP tools.

FastMCP derives input JSON schemas from the typed tool functions in
``server.py``. These Pydantic models validate output shapes returned by the
service layer; ``CreateTicketIn`` documents the create-ticket payload. Identity
is deliberately not an input field: it is resolved by the server from its
configured, validated identity.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_EMPLOYEE_ID = r"^E[0-9]{3,}$"
_TICKET_ID = (
    r"^TK-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class ToolOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LeaveBalanceOut(ToolOutput):
    employee_id: str = Field(pattern=_EMPLOYEE_ID)
    leave_type: Literal["annual", "sick", "wfh"]
    total: int = Field(ge=0)
    used: int = Field(ge=0)
    remaining: int = Field(ge=0)


class LeaveRequestOut(ToolOutput):
    request_id: str = Field(pattern=r"^LR-[A-Z0-9-]+$", max_length=100)
    leave_type: Literal["annual", "sick", "wfh"]
    start_date: str = Field(max_length=40)
    end_date: str = Field(max_length=40)
    status: Literal["pending", "approved", "rejected"]
    reason: str | None = Field(default=None, max_length=2000)


class ItAssetOut(ToolOutput):
    asset_id: str = Field(pattern=r"^AST-[A-Z0-9-]+$", max_length=100)
    asset_type: str = Field(min_length=1, max_length=100)
    model: str | None = Field(default=None, max_length=200)
    serial_number: str | None = Field(default=None, max_length=200)
    assigned_at: str = Field(max_length=40)


class TicketStatusOut(ToolOutput):
    ticket_id: str = Field(pattern=_TICKET_ID)
    employee_id: str = Field(pattern=_EMPLOYEE_ID)
    status: Literal["open", "in_progress", "resolved", "closed"]


class CreateTicketIn(ToolOutput):
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")


class CreateTicketOut(ToolOutput):
    ticket_id: str = Field(pattern=_TICKET_ID)
    status: Literal["open", "in_progress", "resolved", "closed"]
    employee_id: str = Field(pattern=_EMPLOYEE_ID)
    duplicate: bool = False


class ToolPayloadError(ValueError):
    """A safe, non-reflecting error for malformed tool payloads."""


def validate_tool_payload(name: str, payload):
    """Return a normalized JSON-safe payload or raise a generic safe error."""
    try:
        if name == "get_leave_balance":
            if not isinstance(payload, list):
                raise ValueError
            return [LeaveBalanceOut.model_validate(item).model_dump() for item in payload]
        if name == "get_leave_request_status":
            if not isinstance(payload, list):
                raise ValueError
            return [LeaveRequestOut.model_validate(item).model_dump() for item in payload]
        if name == "get_assigned_it_assets":
            if not isinstance(payload, list):
                raise ValueError
            return [ItAssetOut.model_validate(item).model_dump() for item in payload]
        if name == "get_ticket_status":
            if not isinstance(payload, dict):
                raise ValueError
            return TicketStatusOut.model_validate(payload).model_dump()
        if name == "create_ticket":
            if not isinstance(payload, dict):
                raise ValueError
            return CreateTicketOut.model_validate(payload).model_dump()
    except (ValidationError, TypeError, ValueError):
        raise ToolPayloadError("The MCP tool returned an invalid response.") from None
    raise ToolPayloadError("The MCP tool returned an invalid response.")
