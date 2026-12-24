"""Database initialization, schema, and seed integrity (real PostgreSQL)."""
from __future__ import annotations

import psycopg

EXPECTED_TABLES = {
    "departments",
    "employees",
    "leave_balances",
    "leave_requests",
    "it_assets",
    "tickets",
}


def test_schema_tables_exist(super_dsn):
    with psycopg.connect(super_dsn) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public'"
        ).fetchall()
    names = {r[0] for r in rows}
    assert EXPECTED_TABLES.issubset(names)


def test_seed_integrity(app_dsn):
    with psycopg.connect(app_dsn) as conn:
        n_emp = conn.execute("SELECT count(*) FROM employees").fetchone()[0]
        n_dept = conn.execute("SELECT count(*) FROM departments").fetchone()[0]
        n_bal = conn.execute(
            "SELECT count(*) FROM leave_balances WHERE employee_id='E102'"
        ).fetchone()[0]
    assert n_emp >= 15, "expected at least 15 synthetic employees"
    assert n_dept == 5
    assert n_bal == 3, "E102 should have 3 leave types"
    # E102 must exist and balances must be non-negative
    with psycopg.connect(app_dsn) as conn:
        rows = conn.execute(
            "SELECT total, used FROM leave_balances WHERE employee_id='E102'"
        ).fetchall()
    for total, used in rows:
        assert 0 <= used <= total


def test_e102_present_with_consistent_record(app_dsn):
    with psycopg.connect(app_dsn) as conn:
        row = conn.execute(
            "SELECT full_name, role, department_id FROM employees WHERE employee_id='E102'"
        ).fetchone()
    assert row is not None
    assert row[1] == "employee"
    assert row[2] == "D-ENG"


def test_idempotent_reinit(super_dsn, app_dsn):
    from app.db.init import init_database

    tables = (
        "departments",
        "employees",
        "leave_balances",
        "leave_requests",
        "it_assets",
        "tickets",
    )
    with psycopg.connect(app_dsn) as conn:
        before = {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in tables
        }

    init_database(super_dsn, seed=True)  # run again

    with psycopg.connect(app_dsn) as conn:
        after = {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in tables
        }
        seed_tickets = conn.execute(
            "SELECT count(*) FROM tickets WHERE idempotency_key LIKE 'seed-%'"
        ).fetchone()[0]
    assert after == before, "re-initialization must not duplicate or remove rows"
    assert after["employees"] >= 15
    assert seed_tickets == 4


def test_least_privilege_grants(super_dsn):
    with psycopg.connect(super_dsn) as conn:
        privileges = conn.execute(
            "SELECT "
            "has_table_privilege('helpdesk_ro', 'employees', 'SELECT'), "
            "has_table_privilege('helpdesk_ro', 'tickets', 'INSERT'), "
            "has_table_privilege('helpdesk_app', 'tickets', 'INSERT'), "
            "has_table_privilege('helpdesk_app', 'tickets', 'UPDATE'), "
            "has_table_privilege('helpdesk_app', 'employees', 'INSERT')"
        ).fetchone()
    assert privileges == (True, False, True, True, False)
