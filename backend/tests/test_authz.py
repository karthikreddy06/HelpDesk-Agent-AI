"""Authorization enforcement at the service layer (real PostgreSQL)."""
from __future__ import annotations

import pytest
from app.db.connection import get_connection
from app.mcp import service
from app.mcp.errors import AuthzError, InvalidIdentifierError, NotFoundError


@pytest.fixture
def conn(app_dsn):
    with get_connection(app_dsn) as c:
        yield c


def _identity(conn, employee_id):
    return service.resolve_identity(conn, employee_id)


def test_employee_sees_own_leave(conn):
    res = service.get_leave_balance(conn, _identity(conn, "E102"), "E102")
    assert len(res) == 3
    assert all(b["employee_id"] == "E102" for b in res)


def test_cross_employee_denied(conn):
    with pytest.raises(AuthzError):
        service.get_leave_balance(conn, _identity(conn, "E102"), "E103")


def test_hr_can_view_others(conn):
    res = service.get_leave_balance(conn, _identity(conn, "E101"), "E102")
    assert len(res) == 3


def test_it_can_view_others(conn):
    res = service.get_leave_balance(conn, _identity(conn, "E110"), "E102")
    assert len(res) == 3


def test_invalid_employee_id_rejected(conn):
    with pytest.raises(InvalidIdentifierError):
        service.get_leave_balance(conn, _identity(conn, "E102"), "BADID")


def test_unknown_employee_not_found(conn):
    with pytest.raises(NotFoundError):
        _identity(conn, "E999")
    with pytest.raises(NotFoundError):
        service.get_leave_balance(conn, _identity(conn, "E101"), "E999")


def test_assets_own_vs_other(conn):
    own = service.get_assigned_it_assets(conn, _identity(conn, "E102"), "E102")
    assert len(own) >= 1
    with pytest.raises(AuthzError):
        service.get_assigned_it_assets(conn, _identity(conn, "E102"), "E103")


def test_leave_requests_own_only(conn):
    res = service.get_leave_request_status(conn, _identity(conn, "E102"), "E102")
    assert any(r["request_id"] == "LR-0001" for r in res)
    with pytest.raises(AuthzError):
        service.get_leave_request_status(conn, _identity(conn, "E102"), "E101")


def test_raw_identity_string_is_not_accepted(conn):
    # The service requires the server-resolved Identity object, not a bare ID.
    with pytest.raises(AuthzError):
        service.get_leave_balance(conn, "E102", "E102")
