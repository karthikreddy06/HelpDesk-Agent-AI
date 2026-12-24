"""Deterministic PII, address, identifier, and credential redaction.

Valid employee IDs, policy citation IDs, request/asset IDs, dates, and ticket
IDs are protected before scanning so legitimate helpdesk answers remain usable.
The redactor is deliberately conservative for credentials and free-text contact
information; it is not a claim that every possible PII format is detectable.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from typing import Any

_TICKET_ID = re.compile(
    r"\bTK-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_CITATION_ID = re.compile(r"\b[A-Z0-9-]+#[a-z0-9-]+#\d+\b")
_EMPLOYEE_ID = re.compile(r"\bE[0-9]{3,}\b")
_REQUEST_ID = re.compile(r"\bLR-[A-Z0-9-]+\b")
_ASSET_ID = re.compile(r"\bAST-[A-Z0-9-]+\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_PROTECTED_ID = re.compile(
    "|".join(
        pattern.pattern
        for pattern in (_TICKET_ID, _CITATION_ID, _EMPLOYEE_ID, _REQUEST_ID, _ASSET_ID, _DATE)
    )
)

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Replace the complete URI, not just its userinfo. Otherwise the database name
# and internal host remain visible even though the password was removed.
_URL_CREDENTIAL = re.compile(
    r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]+@[^\s]*"
)
_SECRET_KEY = (
    r"(?:api[_ -]?key|apikey|password|passwd|pwd|secret|token|authorization|bearer|"
    r"client[_ -]?secret|access[_ -]?key|private[_ -]?key|connection[_ -]?string|dsn|"
    r"credential|credentials)"
)
_SECRET_ASSIGNMENT = re.compile(
    rf"(?i)[\"']?{_SECRET_KEY}[\"']?\s*[:=]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    re.DOTALL,
)
_KEY_VALUE = re.compile(
    r"\b(?:(?:sk|pk)[-_][A-Za-z0-9_-]{16,}|"
    r"(?:ghp|github_pat|xox[baprs])_[A-Za-z0-9_-]{16,}|"
    r"AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
)
_SSN = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")
_AADHAAR = re.compile(r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])")
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){13,19}(?![\w-])")
_SERIAL = re.compile(r"\bSN-[A-Z0-9-]+\b", re.IGNORECASE)
# Labelled-identifier patterns require an explicit delimiter (":", "=", "#").
# Without one, ordinary policy prose such as "Bank account details should be
# supplied only through the secure finance portal" would be destroyed.
_SERIAL_CONTEXT = re.compile(
    r"(?i)\bserial\s*(?:number|no\.?)?\s*[:=#]\s*[A-Z0-9-]{4,}"
)
_BANK_CONTEXT = re.compile(
    r"(?i)\b(?:bank\s+account|account\s+number|routing\s+number|sort\s+code|iban)\b"
    r"\s*[:=#]\s*[A-Z0-9 -]{6,}"
)
_PASSPORT_CONTEXT = re.compile(
    r"(?i)\b(?:passport|driver['’ ]?s?\s+licen[cs]e|driving\s+licen[cs]e|"
    r"national\s+(?:id|identity)\s+(?:number|id))\b"
    r"\s*[:=#]\s*[A-Z0-9-]{5,}"
)
_LABELED_ID = re.compile(
    r"(?i)\b(?:ssn|social\s+security\s+(?:number|no\.?)|aadhaar|pan|uan|pf\s+number)\b"
    r"\s*[:=#]\s*[A-Z0-9-]{5,}"
)
_POSTAL_CONTEXT = re.compile(
    r"(?i)\b(?:pincode|postal\s+code|zip\s+code)\s*[:#]?\s*\d{5,6}\b"
)
_ADDRESS_CONTEXT = re.compile(
    r"(?i)\b(?:address|street\s+address|home\s+address|residential\s+address|postal\s+address)\b"
    r"\s*[:=#]\s*[^\n;]{5,}"
)
_STREET_ADDRESS = re.compile(
    r"(?i)\b\d{1,5}\s+[A-Z0-9][A-Za-z0-9 .'-]{2,}"
    r"\b(?:street|st\.?|road|rd\.?|avenue|ave\.?|lane|ln\.?|drive|dr\.?|sector|block|cross)\b\.?"
    r"(?:\s*,?\s*[^\n;,]{0,100})?"
)
_PHONE_CANDIDATE = re.compile(r"(?<![\w-])\+?\d[\d\s().-]{6,}\d(?![\w-])")
_SENSITIVE_KEY_NAME = re.compile(
    r"(?i)(?:api[_-]?key|apikey|password|passwd|pwd|secret|token|authorization|bearer|"
    r"client[_-]?secret|access[_-]?key|private[_-]?key|connection[_-]?string|dsn|"
    r"credential|credentials)"
)


def _protect_identifiers(value: str) -> tuple[str, dict[str, str]]:
    protected: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        token = f"__KEEP_{len(protected)}__"
        protected[token] = match.group(0)
        return token

    return _PROTECTED_ID.sub(replace, value), protected


def _restore_identifiers(value: str, protected: dict[str, str]) -> str:
    for token, original in protected.items():
        value = value.replace(token, original)
    return value


def _redact_phone(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    # Require a plausible phone length; this avoids redacting balances and IDs.
    return "[REDACTED_PHONE]" if 10 <= len(digits) <= 15 else match.group(0)


def redact_text(value: str) -> str:
    if not isinstance(value, str):
        return "[REDACTED_VALUE]"
    value, protected = _protect_identifiers(value)
    value = _PRIVATE_KEY.sub("[REDACTED_CREDENTIAL]", value)
    value = _URL_CREDENTIAL.sub("[REDACTED]", value)
    value = _BEARER.sub("[REDACTED_CREDENTIAL]", value)
    value = _KEY_VALUE.sub("[REDACTED_CREDENTIAL]", value)
    value = _SECRET_ASSIGNMENT.sub("[REDACTED_SECRET]", value)
    value = _EMAIL.sub("[REDACTED_EMAIL]", value)
    value = _SSN.sub("[REDACTED_ID]", value)
    value = _CARD.sub("[REDACTED_ID]", value)
    value = _AADHAAR.sub("[REDACTED_ID]", value)
    value = _BANK_CONTEXT.sub("[REDACTED_ID]", value)
    value = _PASSPORT_CONTEXT.sub("[REDACTED_ID]", value)
    value = _LABELED_ID.sub("[REDACTED_ID]", value)
    value = _SERIAL_CONTEXT.sub("[REDACTED_SERIAL]", value)
    value = _SERIAL.sub("[REDACTED_SERIAL]", value)
    value = _POSTAL_CONTEXT.sub("[REDACTED_POSTAL_CODE]", value)
    value = _ADDRESS_CONTEXT.sub("[REDACTED_ADDRESS]", value)
    value = _STREET_ADDRESS.sub("[REDACTED_ADDRESS]", value)
    value = _PHONE_CANDIDATE.sub(_redact_phone, value)
    return _restore_identifiers(value, protected)


def _sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY_NAME.search(key.replace("-", "_")))


def redact_pii(value: Any) -> Any:
    """Recursively redact strings, mapping keys, and sensitive mapping values.

    A mapping such as ``{"api_key": "value"}`` is handled as well as textual
    ``api_key=value`` input. Unknown objects and exceptions are not stringified:
    doing so could accidentally log or return their raw contents.
    """
    if isinstance(value, str):
        return redact_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, BaseException):
        return "[REDACTED_ERROR]"
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            if not isinstance(key, str):
                cleaned["[REDACTED_KEY]"] = redact_pii(item)
                continue
            safe_key = redact_text(key)
            cleaned[safe_key] = (
                "[REDACTED_SECRET]" if _sensitive_key(key) else redact_pii(item)
            )
        return cleaned
    if is_dataclass(value) and not isinstance(value, type):
        return redact_pii(asdict(value))
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return redact_pii(value.model_dump())
    if isinstance(value, (list, tuple)):
        return type(value)(redact_pii(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return [redact_pii(item) for item in value]
    if isinstance(value, bytes):
        return "[REDACTED_BINARY]"
    return "[REDACTED_VALUE]"
