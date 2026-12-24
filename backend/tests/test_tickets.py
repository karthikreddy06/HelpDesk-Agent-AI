"""Ticket creation, duplicate prevention, and status retrieval (real PostgreSQL)."""
from __future__ import annotations

import uuid

import pytest
from app.db.connection import get_connection
from app.mcp import service
from app.mcp.errors import AuthzError, InvalidIdentifierError


@pytest.fixture
def conn(app_dsn):
    with get_connection(app_dsn) as c:
        yield c


def _identity(conn, employee_id="E102"):
    return service.resolve_identity(conn, employee_id)


def test_create_ticket(conn):
    out = service.create_ticket(
        conn,
        _identity(conn),
        "Mouse broken",
        "Need a replacement mouse",
        f"idem-test-{uuid.uuid4().hex}",
    )
    assert out["ticket_id"].startswith("TK-")
    assert out["employee_id"] == "E102"
    assert out["status"] == "open"
    assert out["duplicate"] is False


def test_duplicate_prevention(conn):
    key = f"idem-dup-{uuid.uuid4().hex}"
    first = service.create_ticket(conn, _identity(conn), "Issue A", "desc", key)
    second = service.create_ticket(
        conn, _identity(conn), "Issue A (edited)", "desc2", key
    )
    assert first["ticket_id"] == second["ticket_id"]
    assert first["duplicate"] is False
    assert second["duplicate"] is True
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM tickets WHERE idempotency_key=%s", (key,))
        assert cur.fetchone()[0] == 1


def test_ticket_status_retrieval(conn):
    out = service.create_ticket(
        conn,
        _identity(conn, "E103"),
        "VPN again",
        "Still dropping",
        f"idem-status-{uuid.uuid4().hex}",
    )
    st = service.get_ticket_status(
        conn, _identity(conn, "E103"), out["ticket_id"]
    )
    assert st["status"] == "open"


def test_idempotency_key_cannot_cross_employees(conn):
    key = f"idem-cross-{uuid.uuid4().hex}"
    first = service.create_ticket(conn, _identity(conn), "Issue A", "desc", key)
    with pytest.raises(AuthzError):
        service.create_ticket(conn, _identity(conn, "E103"), "Other", "desc", key)
    with pytest.raises(AuthzError):
        service.get_ticket_status(conn, _identity(conn, "E103"), first["ticket_id"])


def test_invalid_idempotency_key(conn):
    with pytest.raises(InvalidIdentifierError):
        service.create_ticket(conn, _identity(conn), "x", "y", "short")
