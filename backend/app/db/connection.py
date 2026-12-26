"""Thin psycopg connection helper. Parameterized queries only, everywhere."""
from __future__ import annotations

import psycopg

from app.config import get_settings

_settings = None


def _get_settings():
    global _settings
    if _settings is None:
        _settings = get_settings()
    return _settings


def get_connection(dsn: str | None = None, *, autocommit: bool = True) -> psycopg.Connection:
    """Open a connection. Uses the configured least-privilege DSN by default.

    Every caller uses parameterized SQL (see app.mcp.service). No raw SQL is
    ever built from untrusted input.
    """
    dsn = dsn or _get_settings().postgres_dsn
    # Windows may otherwise inherit cp1252, which cannot encode policy Unicode.
    return psycopg.connect(dsn, autocommit=autocommit, options="-c client_encoding=UTF8")
