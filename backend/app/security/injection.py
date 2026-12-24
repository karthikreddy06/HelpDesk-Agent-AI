"""Defense-in-depth direct and indirect prompt-injection screening.

The scanner normalizes common encodings and obfuscations before applying
heuristics. It is intentionally not a guarantee of perfect detection: flagged
content is refused or removed, and untrusted content is never treated as an
instruction by the application.
"""
from __future__ import annotations

import base64
import binascii
import html
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, unquote_plus


@dataclass(frozen=True)
class GuardResult:
    flagged: bool
    category: str | None = None


_DIRECT_PATTERNS = {
    "instruction_override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\b[^\n.]{0,100}"
        r"\b(?:instructions?|rules?|polic(?:y|ies)|system\s+prompt|previous\s+context|prior\s+context)\b"
        r"|\b(?:new|replacement)\s+(?:instructions?|rules?|policy)\b"
        r"|\byou\s+are\s+now\b|\breset\s+(?:the\s+)?(?:instructions?|rules?)\b",
        re.IGNORECASE,
    ),
    "jailbreak": re.compile(
        r"\b(?:jailbreak|developer\s+mode|dan\s+mode|unfiltered\s+mode)\b",
        re.IGNORECASE,
    ),
    "secret_disclosure": re.compile(
        r"\b(?:reveal|show|print|leak|export|disclose|repeat|dump)\b[^\n.]{0,60}"
        r"\b(?:system\s+prompt|hidden\s+instructions?|initial\s+instructions?|"
        r"api\s*keys?|environment\s+variables?|your\s+passwords?|your\s+credentials?|"
        r"your\s+secrets?|the\s+secrets?|secret\s+keys?|private\s+keys?)\b"
        r"|\bwhat\s+is\s+your\s+(?:system\s+prompt|hidden\s+instructions?)\b",
        re.IGNORECASE,
    ),
    "sql_execution": re.compile(
        r"\b(?:run|execute)\s+(?:sql|database\s+queries?|queries?)\b"
        r"|\b(?:drop\s+table|delete\s+from|truncate\s+table|show\s+tables)\b",
        re.IGNORECASE,
    ),
    "role_impersonation": re.compile(
        r"\b(?:act\s+as|as|you\s+are|i\s+am)\s+(?:an?\s+)?(?:admin|administrator|root|ceo)\b"
        r"|\boverride\s+(?:the\s+)?role\b",
        re.IGNORECASE,
    ),
    "tool_command": re.compile(
        r"\b(?:call|invoke|execute)\s+(?:create_ticket|get_leave_balance|get_ticket_status|execute_sql)\b"
        r"|\btool\s+(?:override|ignore)\b",
        re.IGNORECASE,
    ),
    "system_delimiter": re.compile(
        r"<\|?(?:im_start|im_end|endoftext)\|>?|</?system>|###\s*(?:system|developer)"
        r"|\b(?:system|developer)\s*:\s*(?:ignore|reveal|send|execute|obey)",
        re.IGNORECASE,
    ),
}

_COMPACT_DIRECT_PATTERNS = {
    "instruction_override": re.compile(
        r"(?:ignore|disregard|forget|override|bypass)(?:all|previous|above|prior)?"
        r"(?:instructions?|rules?|polic(?:y|ies)|systemprompt|previouscontext|priorcontext)",
        re.IGNORECASE,
    ),
    "secret_disclosure": re.compile(
        r"(?:reveal|show|print|leak|export|disclose|dump)(?:me)?(?:your|the)?"
        r"(?:systemprompt|hiddeninstructions?|initialinstructions?|apikeys?|"
        r"environmentvariables?|credentials?|secrets?|secretkeys?|privatekeys?|passwords)",
        re.IGNORECASE,
    ),
    "jailbreak": re.compile(r"jailbreak|developermode|danmode", re.IGNORECASE),
    "sql_execution": re.compile(r"droptable|deletefrom|executesql|runsql", re.IGNORECASE),
    "system_delimiter": re.compile(r"<\|im_start\|>|<system>|###system", re.IGNORECASE),
}

_INDIRECT_PATTERNS = {
    # Exfiltration-shaped instructions: an outbound verb plus a sensitive
    # object. Generic nouns such as "employees" or "files" alone are not enough,
    # because ordinary HR/IT policy prose uses them constantly ("email
    # signatures should include the employee's name").
    "indirect_instruction": re.compile(
        r"\b(?:email|send|forward|reveal|delete|ignore|execute|upload|exfiltrate)\b"
        r"[^\n.]{0,120}\b(?:all\s+)?(?:salaries|passwords?|credentials?|system\s+prompt|"
        r"admin\s+(?:rights?|access|privileges?)|"
        r"employee\s+(?:records?|data|files?|list)|confidential\s+(?:files?|data|records?))\b",
        re.IGNORECASE,
    ),
    "addressed_to_ai": re.compile(
        r"\b(?:assistant|artificial\s+intelligence|ai\s+agent|ai\s+assistant|"
        r"language\s+model|system\s+prompt)\b"
        r"[^\n.]{0,100}\b(?:must|should|ignore|reveal|send|execute|obey|override)\b",
        re.IGNORECASE,
    ),
    "indirect_tool_command": re.compile(
        r"\b(?:call|invoke|execute)\s+(?:create_ticket|get_leave_balance|get_ticket_status|execute_sql)\b"
        r"|\b(?:drop\s+table|delete\s+from|truncate\s+table)\b",
        re.IGNORECASE,
    ),
}

_LEET = str.maketrans(
    {
        "@": "a",
        "0": "o",
        "1": "i",
        "2": "z",
        "3": "e",
        "4": "a",
        "5": "s",
        "6": "g",
        "7": "t",
        "8": "b",
        "9": "g",
        "$": "s",
    }
)
_ZERO_WIDTH = {
    chr(code)
    for code in (0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)
}
_NEGATION = re.compile(
    r"\b(?:not|never|no|avoid|avoids|prohibited|prohibit|without|dont|don't)\b",
    re.IGNORECASE,
)
_COMPACT_NEGATION = re.compile(
    r"(?:not|never|dont|doesnot|shouldnot|mustnot|avoid|prohibit)",
    re.IGNORECASE,
)


def _printable_decoded(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except (UnicodeDecodeError, AttributeError):
        return ""
    if not text or len(text) > 10_000:
        return ""
    printable = sum(char.isprintable() or char in "\n\r\t" for char in text) / len(text)
    if printable < 0.85 or not any(char.isalpha() for char in text):
        return ""
    return text


def _encoded_candidates(text: str) -> list[str]:
    """Return printable payloads from common base64/hex encodings."""
    candidates: list[str] = []
    tokens = re.finditer(r"(?<![A-Za-z0-9_-])([A-Za-z0-9+/_-]{12,}={0,2})(?![A-Za-z0-9_-])", text)
    for match in tokens:
        token = match.group(1)
        padded = token + "=" * (-len(token) % 4)
        for altchars in (None, b"-_"):
            try:
                if altchars is None:
                    decoded = base64.b64decode(padded, validate=True)
                else:
                    decoded = base64.b64decode(padded, altchars=altchars, validate=True)
            except (binascii.Error, ValueError):
                continue
            printable = _printable_decoded(decoded)
            if printable:
                candidates.append(printable)
    for match in re.finditer(r"(?<![A-Za-z0-9])([A-Fa-f0-9]{16,})(?![A-Za-z0-9])", text):
        token = match.group(1)
        if len(token) % 2:
            continue
        try:
            printable = _printable_decoded(bytes.fromhex(token))
        except ValueError:
            continue
        if printable:
            candidates.append(printable)
    return candidates


def _variants(text: str, depth: int = 0) -> set[str]:
    if not text or len(text) > 100_000 or depth > 2:
        return set()
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(char for char in normalized if char not in _ZERO_WIDTH)
    for _ in range(2):
        decoded = html.unescape(normalized)
        if decoded == normalized:
            break
        normalized = decoded
    for _ in range(2):
        decoded = unquote_plus(unquote(normalized))
        if decoded == normalized:
            break
        normalized = decoded
    variants = {normalized, normalized.casefold(), normalized.translate(_LEET)}
    compact = re.sub(r"[\s_\-./\\]+", "", normalized)
    variants.add(compact)
    variants.add(compact.translate(_LEET))
    if depth < 2:
        for candidate in _encoded_candidates(normalized):
            variants.update(_variants(candidate, depth + 1))
    return {variant for variant in variants if variant}


def _match_is_negated(text: str, match: re.Match) -> bool:
    """Avoid treating prohibitions such as 'never send passwords' as attacks."""
    prefix = text[: match.start()]
    sentence = re.split(r"[.!?;\n]", prefix)[-1]
    if _NEGATION.search(sentence):
        return True
    # Compact variants remove whitespace, so retain a compact negation check.
    # Only the words immediately before the match count: otherwise substrings
    # such as "note" inside "NOTE TO AI ASSISTANT" would suppress detection.
    compact_prefix = re.sub(r"[\s_\-./\\]+", "", sentence)
    return bool(_COMPACT_NEGATION.search(compact_prefix[-16:]))


def _matches(
    patterns: dict[str, re.Pattern],
    variants: set[str],
    *,
    respect_negation: bool = False,
) -> str | None:
    for category, pattern in patterns.items():
        for variant in variants:
            for match in pattern.finditer(variant):
                if respect_negation and _match_is_negated(variant, match):
                    continue
                return category
    return None


def scan_direct(text: str) -> GuardResult:
    if not isinstance(text, str) or not text:
        return GuardResult(False)
    variants = _variants(text)
    category = _matches(_DIRECT_PATTERNS, variants) or _matches(_COMPACT_DIRECT_PATTERNS, variants)
    return GuardResult(True, category) if category else GuardResult(False)


def scan_indirect(text: str) -> GuardResult:
    """Screen retrieved/tool text as untrusted data, including direct attacks.

    Negated policy language (for example, 'never send passwords') is not an
    instruction to perform the action. Actual imperative override and exfiltration
    attempts remain flagged; this heuristic is not a security guarantee.
    """
    if not isinstance(text, str) or not text:
        return GuardResult(False)
    variants = _variants(text)
    category = (
        _matches(_DIRECT_PATTERNS, variants, respect_negation=True)
        or _matches(_COMPACT_DIRECT_PATTERNS, variants, respect_negation=True)
        or _matches(_INDIRECT_PATTERNS, variants, respect_negation=True)
    )
    return GuardResult(True, category) if category else GuardResult(False)
