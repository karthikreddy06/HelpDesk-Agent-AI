"""Standalone FastMCP server for Northwind Labs HR/IT data.

Uses the official MCP SDK's FastMCP wrapper (pinned to mcp 1.30.0). The agent
never receives a database connection or a raw-SQL tool. The server resolves its
demo identity and role from PostgreSQL before every tool call; tool callers
cannot supply an identity or role.

Phase 1 is demo-only. Production authentication is intentionally not claimed;
``APP_ENV=production`` fails closed until a trusted authenticated identity
resolver is implemented.
"""
from __future__ import annotations

import logging
import os
from typing import Annotated, Literal

import psycopg
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.shared.exceptions import McpError
from mcp.types import ErrorData
from pydantic import Field

from app.config import get_settings
from app.db.connection import get_connection
from app.logging import configure_logging, redact
from app.mcp import service
from app.mcp.contracts import (
    CreateTicketOut,
    ItAssetOut,
    LeaveBalanceOut,
    LeaveRequestOut,
    TicketStatusOut,
)
from app.mcp.errors import (
    AuthzError,
    DatabaseError,
    InvalidIdentifierError,
    NotFoundError,
)
from app.security.validation import validate_employee_id

logger = logging.getLogger("helpdesk.mcp")

_EID = r"^E[0-9]{3,}$"
_TID = (
    r"^TK-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_KEY = r"^[A-Za-z0-9_-]{8,128}$"

# MCP JSON-RPC error codes (integers, per spec).
_INVALID_PARAMS = -32602
_METHOD_NOT_FOUND = -32601
_INTERNAL_ERROR = -32603

_ALLOWED_ARGS = {
    "get_leave_balance": {"target_id", "leave_type"},
    "get_leave_request_status": {"target_id"},
    "get_assigned_it_assets": {"target_id"},
    "get_ticket_status": {"ticket_id"},
    "create_ticket": {"subject", "description", "idempotency_key"},
}


class _SafeToolError(ToolError):
    """Internal marker for errors already safe to return to an MCP client."""


class StrictFastMCP(FastMCP):
    """FastMCP with strict arguments and sanitized tool/validation errors."""

    async def call_tool(self, name: str, arguments: dict):
        allowed = _ALLOWED_ARGS.get(name)
        if allowed is None:
            raise ToolError("Unknown tool.")
        if not isinstance(arguments, dict) or set(arguments) - allowed:
            # FastMCP 1.x otherwise ignores extra fields. In particular, never
            # allow a caller to smuggle requesting_id or a role into a tool.
            raise ToolError("Unexpected arguments are not allowed.")
        try:
            return await super().call_tool(name, arguments)
        except ToolError as e:
            # FastMCP wraps tool exceptions and Pydantic validation errors in a
            # new ToolError. Preserve only our explicitly safe domain errors;
            # validation errors often echo the rejected input and must not escape.
            if isinstance(e, _SafeToolError):
                raise ToolError(str(e)) from None
            cause = e.__cause__
            while cause is not None:
                if isinstance(cause, _SafeToolError):
                    raise ToolError(str(cause)) from None
                cause = cause.__cause__
            raise ToolError("Invalid tool arguments.") from None


# FastMCP owns the official stdio/SSE/streamable-HTTP transports. Host/port are
# read from the same environment-based settings as the rest of the app.
_settings = get_settings()
mcp = StrictFastMCP(
    "northwind-hr-mcp",
    host=_settings.mcp_host,
    port=_settings.mcp_port,
)


def _fail(msg: str, code: int = _INVALID_PARAMS) -> None:
    raise McpError(ErrorData(code=code, message=msg))


def _dispatch(name: str, args: dict):
    """Execute one scoped tool with a server-resolved identity.

    Kept separate from the FastMCP decorators so the authorization and error
    boundary can be tested directly as well as through a real MCP client.
    """
    allowed = _ALLOWED_ARGS.get(name)
    if allowed is None:
        # Never reflect caller-supplied text back through an error message.
        _fail("Unknown tool.", _METHOD_NOT_FOUND)
    if not isinstance(args, dict) or set(args) - allowed:
        # FastMCP 1.x does not reject extra fields by default. Explicitly reject
        # them so a caller cannot smuggle requesting_id or other identity data.
        _fail("Unexpected arguments are not allowed.")
    try:
        settings = get_settings()
        with get_connection() as conn:
            if getattr(settings, "auth_mode", "demo") == "employee":
                bound = os.environ.get("MCP_BOUND_EMPLOYEE_ID", "")
                if (settings.mcp_transport != "stdio" or
                    os.environ.get("MCP_TRUSTED_IDENTITY") != "1" or
                    not validate_employee_id(bound)):
                    raise AuthzError("Trusted employee identity is unavailable.")
                employee_id = bound
            elif settings.is_production:
                raise AuthzError(
                    "Production authentication is not configured; refusing demo identity."
                )
            else:
                employee_id = settings.demo_employee_id
            # The only identity source is server configuration + DB role lookup.
            identity = service.resolve_identity(conn, employee_id)
            if name == "get_leave_balance":
                return service.get_leave_balance(
                    conn, identity, args["target_id"], args.get("leave_type")
                )
            if name == "get_leave_request_status":
                return service.get_leave_request_status(conn, identity, args["target_id"])
            if name == "get_assigned_it_assets":
                return service.get_assigned_it_assets(conn, identity, args["target_id"])
            if name == "get_ticket_status":
                return service.get_ticket_status(conn, identity, args["ticket_id"])
            if name == "create_ticket":
                return service.create_ticket(
                    conn,
                    identity,
                    args["subject"],
                    args["description"],
                    args["idempotency_key"],
                )
    except (InvalidIdentifierError, NotFoundError, AuthzError) as e:
        _fail(str(e))
    except DatabaseError as e:
        _fail(str(e), _INTERNAL_ERROR)
    except psycopg.Error:
        # Do not log exc_info: raw DB exceptions can contain DSNs or SQL.
        logger.error("MCP tool database error")
        _fail("A database error occurred. Please try again later.", _INTERNAL_ERROR)
    except KeyError:
        _fail("Missing required argument.")
    except McpError:
        raise
    except Exception:  # noqa: BLE001 - sanitize every unexpected failure
        # Keep unexpected exception details out of logs as well as client output.
        logger.error("Unexpected MCP tool error")
        _fail("An unexpected error occurred. Please try again later.", _INTERNAL_ERROR)


def _tool_call(name: str, args: dict):
    """Convert internal protocol errors to FastMCP's safe tool error type."""
    try:
        return _dispatch(name, args)
    except McpError as e:
        raise _SafeToolError(e.error.message) from None


@mcp.tool(
    description="Leave balances for the server-bound employee; HR/IT may query another employee."
)
def get_leave_balance(
    target_id: Annotated[str, Field(pattern=_EID)],
    leave_type: Literal["annual", "sick", "wfh"] | None = None,
) -> list[LeaveBalanceOut]:
    raw = _tool_call(
        "get_leave_balance", {"target_id": target_id, "leave_type": leave_type}
    )
    return [LeaveBalanceOut.model_validate(item) for item in raw]


@mcp.tool(description="Leave requests and statuses for an authorized employee.")
def get_leave_request_status(
    target_id: Annotated[str, Field(pattern=_EID)],
) -> list[LeaveRequestOut]:
    raw = _tool_call("get_leave_request_status", {"target_id": target_id})
    return [LeaveRequestOut.model_validate(item) for item in raw]


@mcp.tool(description="IT assets assigned to an authorized employee.")
def get_assigned_it_assets(
    target_id: Annotated[str, Field(pattern=_EID)],
) -> list[ItAssetOut]:
    raw = _tool_call("get_assigned_it_assets", {"target_id": target_id})
    return [ItAssetOut.model_validate(item) for item in raw]


@mcp.tool(
    description="Status of a helpdesk ticket owned by the bound employee or visible to HR/IT."
)
def get_ticket_status(
    ticket_id: Annotated[str, Field(pattern=_TID)],
) -> TicketStatusOut:
    raw = _tool_call("get_ticket_status", {"ticket_id": ticket_id})
    return TicketStatusOut.model_validate(raw)


@mcp.tool(description="Create an idempotent helpdesk ticket for the server-bound employee.")
def create_ticket(
    subject: Annotated[str, Field(min_length=1, max_length=200)],
    description: Annotated[str, Field(min_length=1, max_length=2000)],
    idempotency_key: Annotated[str, Field(pattern=_KEY)],
) -> CreateTicketOut:
    raw = _tool_call(
        "create_ticket",
        {
            "subject": subject,
            "description": description,
            "idempotency_key": idempotency_key,
        },
    )
    return CreateTicketOut.model_validate(raw)


if __name__ == "__main__":
    settings = get_settings()
    configure_logging(settings.log_level)
    if not validate_employee_id(settings.demo_employee_id):
        # The demo identity is server configuration, but a malformed value must
        # fail at startup with a fixed message rather than per tool call.
        raise SystemExit("DEMO_EMPLOYEE_ID is not a valid employee identifier.")
    logger.info("Starting Northwind HR FastMCP server (transport=%s)", settings.mcp_transport)
    logger.debug("DSN configured: %s", redact(settings.postgres_dsn))
    if settings.mcp_transport == "stdio":
        mcp.run(transport="stdio")
    elif settings.mcp_transport == "sse":
        mcp.run(transport="sse")
    elif settings.mcp_transport == "streamable-http":
        mcp.run(transport="streamable-http")
    else:
        raise SystemExit(
            "Unsupported MCP_TRANSPORT; use stdio, sse, or streamable-http"
        )
