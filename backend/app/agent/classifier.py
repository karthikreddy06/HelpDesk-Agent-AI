"""Deterministic intent and tool planning for the compiled graph.

The classifier is a guardrail/routing aid, not a replacement for real LLM
inference. Policy answers still use the configured structured LLM provider.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.security.validation import TICKET_ID_RE

_EMPLOYEE_ID = re.compile(r"\bE[0-9]{3,}\b")
_TICKET_ID = re.compile(TICKET_ID_RE.pattern.removeprefix("^").removesuffix("$"))
_OUT_OF_DOMAIN = re.compile(
    r"\b(?:poem|poetry|stock price|weather|joke|song lyrics|movie plot|politics)\b",
    re.IGNORECASE,
)
_POLICY_TERMS = re.compile(
    r"\b(?:policy|rules|entitlement|eligib\w*|expenses?|reimbursement|onboarding|"
    r"offboarding|payroll|payslip|password|vpn|email signature|data handling|"
    r"incident response|access review|asset return|work.from.home|annual leave policy|"
    r"sick leave policy|network access)\b",
    re.IGNORECASE,
)
_EMPLOYEE_TERMS = re.compile(
    r"\b(?:my|employee|leave balance|leave days|leave requests?|assigned assets?|"
    r"it assets?|devices?|laptop|monitor|ticket status)\b",
    re.IGNORECASE,
)
_CREATE_TERMS = re.compile(
    r"\b(?:create|open|report|request)\s+(?:a\s+)?(?:helpdesk\s+)?ticket\b|"
    r"\b(?:laptop|computer|monitor|email|vpn)\s+(?:won't|will not|doesn't|does not)\s+(?:boot|work|connect)\b",
    re.IGNORECASE,
)
_STATUS_TERMS = re.compile(r"\b(?:ticket\s+status|status\s+of\s+(?:my\s+)?ticket)\b", re.IGNORECASE)
_CONFIRMATION = re.compile(r"^\s*(?:yes|confirm|confirmed|proceed|approve|go ahead|create it)\s*[.!]?\s*$", re.IGNORECASE)


@dataclass
class Classification:
    intent: str
    tool_plans: list[dict] = field(default_factory=list)
    target_id: str | None = None
    ticket_id: str | None = None
    ticket_draft: dict | None = None
    confirmed: bool = False
    reason: str = ""


def _ticket_id(text: str) -> str | None:
    match = _TICKET_ID.search(text)
    return match.group(0) if match else None


def _draft(text: str) -> dict | None:
    cleaned = re.sub(
        r"^\s*(?:please\s+)?(?:create|open|report|request)\s+(?:a\s+)?(?:helpdesk\s+)?ticket\s*[:\-]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = cleaned.strip(" ,.!:")
    if not cleaned or len(cleaned) < 3:
        return None
    subject = cleaned.splitlines()[0][:200]
    return {"subject": subject, "description": cleaned[:2000]}


def _employee_plans(text: str, employee_id: str) -> tuple[list[dict], str]:
    ids = _EMPLOYEE_ID.findall(text)
    target = ids[-1] if ids else employee_id
    lower = text.lower()
    plans: list[dict] = []
    if any(term in lower for term in ("asset", "laptop", "monitor", "device")):
        plans.append({"name": "get_assigned_it_assets", "args": {"target_id": target}})
    if any(term in lower for term in ("leave request", "leave requests", "leave status")):
        plans.append({"name": "get_leave_request_status", "args": {"target_id": target}})
    if not plans or any(term in lower for term in ("balance", "leave days", "leave", "days left")):
        args = {"target_id": target}
        for phrase, leave_type in (("sick leave", "sick"), ("annual leave", "annual"), ("wfh leave", "wfh")):
            if phrase in lower:
                args["leave_type"] = leave_type
                break
        plans.insert(0, {"name": "get_leave_balance", "args": args})
    return plans, target


def classify_message(
    message: str,
    employee_id: str,
    *,
    pending_ticket: dict | None = None,
    confirmed: bool = False,
) -> Classification:
    text = message.strip()
    lower = text.lower()
    if _OUT_OF_DOMAIN.search(text):
        return Classification("refusal", reason="out_of_domain")

    # A pending ticket is the only context in which a short confirmation can
    # authorize creation. No other yes/no message can trigger a ticket write.
    if pending_ticket and _CONFIRMATION.match(text):
        return Classification(
            "ticket_create",
            tool_plans=[],
            ticket_draft=pending_ticket,
            confirmed=True,
            reason="confirmed_pending_ticket",
        )

    ticket_id = _ticket_id(text)
    if ticket_id or _STATUS_TERMS.search(text):
        if not ticket_id:
            return Classification(
                "clarification",
                reason="ticket_id_required",
            )
        return Classification(
            "ticket_status",
            tool_plans=[{"name": "get_ticket_status", "args": {"ticket_id": ticket_id}}],
            ticket_id=ticket_id,
        )

    if _CREATE_TERMS.search(text):
        draft = _draft(text)
        if draft is None:
            return Classification("clarification", reason="ticket_details_required")
        return Classification(
            "ticket_create",
            ticket_draft=draft,
            confirmed=confirmed,
            reason="confirmation_required",
        )

    has_employee = bool(_EMPLOYEE_ID.search(text) or _EMPLOYEE_TERMS.search(text))
    has_policy = bool(_POLICY_TERMS.search(text))
    if has_employee and has_policy:
        plans, target = _employee_plans(text, employee_id)
        return Classification("combined", plans, target)
    if has_employee:
        plans, target = _employee_plans(text, employee_id)
        return Classification("employee", plans, target)
    if has_policy or "?" in text:
        return Classification("policy", reason="policy_retrieval")
    if len(text) < 3 or lower in {"help", "hello", "hi"}:
        return Classification("clarification", reason="unclear_request")
    return Classification("refusal", reason="out_of_domain")
