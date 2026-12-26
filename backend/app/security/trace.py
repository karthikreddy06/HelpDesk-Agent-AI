"""Allowlisted sanitization for execution traces and structured errors."""
from __future__ import annotations

import math
import re
from typing import Any

from app.security.pii import redact_pii
from app.security.validation import TOOL_ALLOWLIST

_NODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_CITATION = re.compile(r"^[A-Z0-9-]+#[a-z0-9-]+#\d+$")
_TRACE_KEYS = {
    "node",
    "tool",
    "tools",
    "mode",
    "provider",
    "intent",
    "error",
    "reason",
    "blocked",
    "blocked_tool_results",
    "chunks",
    "citations",
    "awaiting_confirmation",
    "confirmed",
    "cancelled",
}
_SAFE_MESSAGES = {
    "The agent pipeline failed safely.",
    "I could not complete that request. Please try again or contact support.",
    "Policy retrieval is unavailable.",
    "The employee data service is unavailable.",
    "Not authorized to access that employee's records.",
    "The MCP tool request failed.",
    "The AI answer service is unavailable. Configure Groq or Ollama; no answer was generated.",
    "The AI answer service failed safely.",
    "The AI returned an invalid response.",
    "No authorized tool result was returned.",
    "Tool arguments are invalid.",
    "Ticket details are incomplete.",
    "Tool output failed safety screening.",
    "The chat pipeline failed safely.",
    "The request could not be completed.",
}


def _token(value: Any, fallback: str | None = None) -> str | None:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        return fallback
    return value


def sanitize_trace(trace: Any) -> list[dict]:
    """Keep only known, scalar trace metadata; never copy arbitrary payloads."""
    if not isinstance(trace, (list, tuple)):
        return []
    cleaned_trace: list[dict] = []
    for entry in trace:
        if not isinstance(entry, dict):
            continue
        node = _token(entry.get("node"), "unknown")
        cleaned: dict[str, Any] = {"node": node or "unknown"}
        for key in _TRACE_KEYS - {"node"}:
            if key not in entry:
                continue
            value = entry[key]
            if key in {"tool"}:
                if value in TOOL_ALLOWLIST:
                    cleaned[key] = value
                continue
            if key == "tools":
                if isinstance(value, (list, tuple)):
                    cleaned[key] = [item for item in value if item in TOOL_ALLOWLIST]
                continue
            if key == "citations":
                if isinstance(value, (list, tuple)):
                    cleaned[key] = [
                        item for item in value if isinstance(item, str) and _CITATION.fullmatch(item)
                    ]
                continue
            if key in {"mode", "provider", "intent", "error", "reason"}:
                token = _token(value)
                if token is not None:
                    cleaned[key] = token
                elif key == "error":
                    cleaned[key] = "failure"
                continue
            if key == "blocked":
                if isinstance(value, bool):
                    cleaned[key] = value
                else:
                    token = _token(value)
                    if token is not None:
                        cleaned[key] = token
                continue
            if key in {"awaiting_confirmation", "confirmed", "cancelled"}:
                if isinstance(value, bool):
                    cleaned[key] = value
                continue
            if isinstance(value, bool) or isinstance(value, (int, float)) and math.isfinite(value):
                cleaned[key] = value
        cleaned_trace.append(cleaned)
    return cleaned_trace


def sanitize_error(error: Any) -> dict:
    """Return a fixed safe error shape without reflecting exception text."""
    if not isinstance(error, dict):
        return {"code": "failure", "message": "The request could not be completed."}
    code = _token(error.get("code"), "failure") or "failure"
    message = error.get("message")
    if message not in _SAFE_MESSAGES:
        message = "The request could not be completed."
    return {"code": code, "message": redact_pii(message)}
