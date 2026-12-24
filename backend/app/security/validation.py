"""Input and MCP tool allowlist validation shared by graph and API."""
from __future__ import annotations

import re
from collections.abc import Iterable

EMPLOYEE_ID_RE = re.compile(r"^E[0-9]{3,}$")
TICKET_ID_RE = re.compile(
    r"^TK-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

# The graph can request only these operations, and only for its intended route.
TOOL_ALLOWLIST = {
    "get_leave_balance",
    "get_leave_request_status",
    "get_assigned_it_assets",
    "get_ticket_status",
    "create_ticket",
}
_TOOL_ARGS = {
    "get_leave_balance": {"target_id", "leave_type"},
    "get_leave_request_status": {"target_id"},
    "get_assigned_it_assets": {"target_id"},
    "get_ticket_status": {"ticket_id"},
    "create_ticket": {"subject", "description", "idempotency_key"},
}
_REQUIRED_ARGS = {
    "get_leave_balance": {"target_id"},
    "get_leave_request_status": {"target_id"},
    "get_assigned_it_assets": {"target_id"},
    "get_ticket_status": {"ticket_id"},
    "create_ticket": {"subject", "description", "idempotency_key"},
}
_FORBIDDEN_ARGS = {"requesting_id", "role", "employee_id", "sql", "query"}


class ToolValidationError(ValueError):
    pass


def validate_employee_id(value: str) -> bool:
    return isinstance(value, str) and bool(EMPLOYEE_ID_RE.fullmatch(value))


def validate_ticket_id(value: str) -> bool:
    return isinstance(value, str) and bool(TICKET_ID_RE.fullmatch(value))


def validate_tool_plans(plans: Iterable[dict], allowed: Iterable[str] | None = None) -> None:
    """Validate the complete tool boundary, not just the tool name.

    Required arguments, identifier formats, string limits, and idempotency keys
    are checked before a subprocess or remote MCP session is opened. All errors
    are generic so rejected input is never reflected into logs or responses.
    """
    if isinstance(plans, (str, bytes)) or not isinstance(plans, Iterable):
        raise ToolValidationError("Tool plans must be a collection.")
    allowed_set = set(TOOL_ALLOWLIST if allowed is None else allowed)
    for plan in plans:
        if not isinstance(plan, dict) or set(plan) - {"name", "args"}:
            raise ToolValidationError("Invalid tool plan.")
        name = plan.get("name")
        args = plan.get("args")
        if not isinstance(name, str) or name not in TOOL_ALLOWLIST or name not in allowed_set:
            raise ToolValidationError("Tool is not allowed for this request.")
        if not isinstance(args, dict) or set(args) - _TOOL_ARGS[name]:
            raise ToolValidationError("Tool arguments are not allowed.")
        if _FORBIDDEN_ARGS & set(args) or not _REQUIRED_ARGS[name] <= set(args):
            raise ToolValidationError("Tool arguments are incomplete or forbidden.")
        if name == "get_ticket_status":
            if not validate_ticket_id(args.get("ticket_id")):
                raise ToolValidationError("Invalid ticket identifier.")
            continue
        if name == "create_ticket":
            subject = args.get("subject")
            description = args.get("description")
            key = args.get("idempotency_key")
            if (
                not isinstance(subject, str)
                or not subject.strip()
                or len(subject.strip()) > 200
                or not isinstance(description, str)
                or not description.strip()
                or len(description.strip()) > 2000
                or not isinstance(key, str)
                or not IDEMPOTENCY_KEY_RE.fullmatch(key)
            ):
                raise ToolValidationError("Invalid ticket creation arguments.")
            continue
        if not validate_employee_id(args.get("target_id")):
            raise ToolValidationError("Invalid employee identifier.")
        if "leave_type" in args and args["leave_type"] not in (None, "annual", "sick", "wfh"):
            raise ToolValidationError("Invalid leave type.")
