-- Northwind Labs HR/IT schema (fully synthetic / fictional).
-- Idempotent: safe to run repeatedly. No real employee data.
-- Enforced via CHECK constraints + FOREIGN KEYS.

CREATE TABLE IF NOT EXISTS departments (
    department_id TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    cost_center   TEXT
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id TEXT PRIMARY KEY CHECK (employee_id ~ '^E[0-9]{3,}$'),
    full_name   TEXT NOT NULL,
    email       TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('employee', 'hr', 'it')),
    department_id TEXT REFERENCES departments(department_id),
    manager_id  TEXT REFERENCES employees(employee_id)
);

CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id TEXT REFERENCES employees(employee_id) ON DELETE CASCADE,
    leave_type  TEXT NOT NULL CHECK (leave_type IN ('annual', 'sick', 'wfh')),
    total       INTEGER NOT NULL DEFAULT 0,
    used        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (employee_id, leave_type)
);

CREATE TABLE IF NOT EXISTS leave_requests (
    request_id  TEXT PRIMARY KEY,
    employee_id TEXT REFERENCES employees(employee_id) ON DELETE CASCADE,
    leave_type  TEXT NOT NULL CHECK (leave_type IN ('annual', 'sick', 'wfh')),
    start_date  DATE NOT NULL,
    end_date    DATE NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    reason      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS it_assets (
    asset_id      TEXT PRIMARY KEY,
    employee_id   TEXT REFERENCES employees(employee_id) ON DELETE CASCADE,
    asset_type    TEXT NOT NULL,
    model         TEXT,
    serial_number TEXT,
    assigned_at   DATE NOT NULL DEFAULT CURRENT_DATE
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id       TEXT PRIMARY KEY DEFAULT ('TK-' || gen_random_uuid()::text),
    employee_id     TEXT REFERENCES employees(employee_id) ON DELETE CASCADE,
    subject         TEXT NOT NULL,
    description     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    idempotency_key TEXT UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at     TIMESTAMPTZ
);
