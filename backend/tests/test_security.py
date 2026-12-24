"""Security: injection resistance, identity binding, and failure sanitization."""
from __future__ import annotations

from types import SimpleNamespace

import psycopg
import pytest
from app.db.connection import get_connection
from app.logging import redact
from app.mcp import server, service
from app.mcp.errors import AuthzError, InvalidIdentifierError


@pytest.fixture
def conn(app_dsn):
    with get_connection(app_dsn) as c:
        yield c


def _identity(conn, employee_id="E102"):
    return service.resolve_identity(conn, employee_id)


def test_sql_injection_in_employee_id(conn):
    with pytest.raises(InvalidIdentifierError):
        service.get_leave_balance(conn, _identity(conn), "E102' OR '1'='1")


def test_sql_injection_in_leave_type(conn):
    with pytest.raises(InvalidIdentifierError):
        service.get_leave_balance(
            conn,
            _identity(conn),
            "E102",
            leave_type="annual'; DROP TABLE employees;--",
        )


def test_sql_injection_in_ticket_id(conn):
    with pytest.raises(InvalidIdentifierError):
        service.get_ticket_status(conn, _identity(conn), "TK-'); SELECT 1;--")


def test_cross_employee_data_not_leaked(conn):
    with pytest.raises(AuthzError):
        service.get_leave_balance(conn, _identity(conn), "E105")


def test_ticket_status_authorization(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ticket_id FROM tickets WHERE idempotency_key='seed-E102-vpn'"
        )
        tid = cur.fetchone()[0]
    st = service.get_ticket_status(conn, _identity(conn), tid)
    assert st["status"] == "open"
    with pytest.raises(AuthzError):
        service.get_ticket_status(conn, _identity(conn, "E103"), tid)


def test_db_failure_is_sanitized(monkeypatch, caplog):
    def _boom(*a, **k):
        raise psycopg.OperationalError(
            "FATAL: password authentication failed for user 'postgres'"
        )

    monkeypatch.setattr(server, "get_connection", _boom)
    with pytest.raises(server.McpError) as exc:
        server._dispatch("get_leave_balance", {"target_id": "E102"})
    msg = exc.value.error.message.lower()
    assert "password" not in msg  # raw detail never surfaced
    assert "database error" in msg
    assert "FATAL" not in caplog.text
    assert "password authentication" not in caplog.text


def test_production_refuses_demo_identity(monkeypatch, app_dsn):
    monkeypatch.setattr(
        server, "get_settings", lambda: SimpleNamespace(is_production=True)
    )
    monkeypatch.setattr(server, "get_connection", lambda: get_connection(app_dsn))
    with pytest.raises(server.McpError) as exc:
        server._dispatch("get_leave_balance", {"target_id": "E102"})
    assert "production authentication" in exc.value.error.message.lower()


def test_redactor_masks_credentials_and_email():
    raw = (
        "postgresql://u:uri-secret@example/db "
        "host=localhost password=kw-secret person@example.com"
    )
    cleaned = redact(raw)
    assert "uri-secret" not in cleaned
    assert "kw-secret" not in cleaned
    assert "person@example.com" not in cleaned
    assert "[REDACTED]" in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
