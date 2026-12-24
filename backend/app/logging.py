"""Sanitized structured logging.

The filter formats the complete record before redaction, including non-string
arguments and exceptions. This prevents a secret hidden in a mapping or an
exception from bypassing a string-only filter.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from app.security.pii import redact_pii, redact_text

_SYSTEM_PROMPT = re.compile(
    r"(?i)(?:system\s+prompt|hidden\s+instructions?|you\s+are\s+the\s+northwind\s+labs\s+hr/it\s+helpdesk\s+assistant)"
)


def redact(value: Any) -> str:
    if isinstance(value, BaseException):
        return "[REDACTED_ERROR]"
    if isinstance(value, str):
        cleaned = redact_text(value)
    else:
        cleaned = str(redact_pii(value))
    if _SYSTEM_PROMPT.search(cleaned):
        return "[REDACTED_SYSTEM_PROMPT]"
    return cleaned


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - malformed records must not leak either
            message = "[UNFORMATTED_LOG_RECORD]"
        record.msg = redact(message)
        record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactingFilter())
    logging.basicConfig(
        level=getattr(logging, str(level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[handler],
        force=True,
    )
