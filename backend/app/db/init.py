"""Idempotent database initialization using superuser credentials.

This is run once (locally via scripts/init_db.py, or by the `init-db` Docker
service) BEFORE the least-privilege MCP server starts. It creates the schema,
seeds synthetic data, and provisions the scoped roles.
"""
from __future__ import annotations

import re
from pathlib import Path

from psycopg import sql

from app.db.connection import get_connection

_SCHEMA = Path(__file__).parent / "schema.sql"
_SEED = Path(__file__).parent / "seed.sql"
_ROLES = Path(__file__).parent / "roles.sql"


def _split_sql(sql: str) -> list[str]:
    """Split on top-level semicolons, respecting $-quoting, 'quotes', and -- / * * comments."""
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_dollar = False
    dollar_tag = ""
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            buf.append(ch)
            i += 1
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_dollar:
            buf.append(ch)
            if ch == "$" and sql[i : i + len(dollar_tag)] == dollar_tag:
                in_dollar = False
                dollar_tag = ""
            i += 1
            continue
        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$":
            m = re.match(r"\$([A-Za-z_]\w*)?\$", sql[i:])
            if m:
                dollar_tag = m.group(0)
                in_dollar = True
                buf.append(dollar_tag)
                i += len(dollar_tag)
                continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _run_file(conn, path: Path) -> None:
    sql = Path(path).read_text(encoding="utf-8")
    for stmt in _split_sql(sql):
        conn.execute(stmt)
    conn.commit()


def init_database(
    dsn: str,
    *,
    seed: bool = True,
    app_password: str | None = None,
    ro_password: str | None = None,
) -> str:
    """Create schema, seed, and provision roles. Safe to run repeatedly.

    Passwords are supplied by the caller (normally environment variables) and
    quoted with psycopg's SQL literal helper; they are never interpolated into
    data queries or logged. Omitting them leaves existing role passwords alone.
    """
    with get_connection(dsn, autocommit=False) as conn:
        _run_file(conn, _SCHEMA)
        _run_file(conn, Path(__file__).with_name("enterprise.sql"))
        if seed:
            _run_file(conn, _SEED)
        _run_file(conn, _ROLES)
        if app_password is not None:
            conn.execute(
                sql.SQL("ALTER ROLE helpdesk_app WITH LOGIN PASSWORD {}").format(
                    sql.Literal(app_password)
                )
            )
        if ro_password is not None:
            conn.execute(
                sql.SQL("ALTER ROLE helpdesk_ro WITH LOGIN PASSWORD {}").format(
                    sql.Literal(ro_password)
                )
            )
        conn.commit()
    return dsn
