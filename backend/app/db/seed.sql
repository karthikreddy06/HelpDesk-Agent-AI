-- Synthetic seed data for "Northwind Labs". Fictional people, .example emails.
-- Idempotent via ON CONFLICT DO NOTHING.

-- Departments
INSERT INTO departments (department_id, name, cost_center) VALUES
    ('D-ENG', 'Engineering', 'CC-100'),
    ('D-HR',  'Human Resources', 'CC-200'),
    ('D-IT',  'Information Technology', 'CC-300'),
    ('D-SAL', 'Sales', 'CC-400'),
    ('D-FIN', 'Finance', 'CC-500')
ON CONFLICT (department_id) DO NOTHING;

-- Employees (>= 15, includes E102). manager_id set below.
INSERT INTO employees (employee_id, full_name, email, role, department_id) VALUES
    ('E101', 'Priya Sharma',  'priya.sharma@northwindlabs.example',  'hr',       'D-HR'),
    ('E102', 'Arjun Mehta',   'arjun.mehta@northwindlabs.example',   'employee', 'D-ENG'),
    ('E103', 'Kavya Nair',    'kavya.nair@northwindlabs.example',    'employee', 'D-ENG'),
    ('E104', 'Rohan Das',     'rohan.das@northwindlabs.example',     'employee', 'D-ENG'),
    ('E105', 'Suresh Iyer',   'suresh.iyer@northwindlabs.example',   'employee', 'D-ENG'),
    ('E106', 'Neha Gupta',    'neha.gupta@northwindlabs.example',    'employee', 'D-SAL'),
    ('E107', 'Vikram Rao',    'vikram.rao@northwindlabs.example',    'employee', 'D-SAL'),
    ('E108', 'Anita Verma',   'anita.verma@northwindlabs.example',   'employee', 'D-FIN'),
    ('E109', 'Karan Patel',   'karan.patel@northwindlabs.example',   'employee', 'D-FIN'),
    ('E110', 'Deepak Kumar',  'deepak.kumar@northwindlabs.example',  'it',       'D-IT'),
    ('E111', 'Lakshmi Menon', 'lakshmi.menon@northwindlabs.example', 'it',       'D-IT'),
    ('E112', 'Sanjay Bose',   'sanjay.bose@northwindlabs.example',   'employee', 'D-ENG'),
    ('E113', 'Meera Iyer',    'meera.iyer@northwindlabs.example',    'hr',       'D-HR'),
    ('E114', 'Rahul Sen',     'rahul.sen@northwindlabs.example',     'employee', 'D-ENG'),
    ('E115', 'Pooja Reddy',   'pooja.reddy@northwindlabs.example',   'employee', 'D-SAL'),
    ('E116', 'Aditya Shah',   'aditya.shah@northwindlabs.example',   'employee', 'D-FIN')
ON CONFLICT (employee_id) DO NOTHING;

-- Reporting lines
UPDATE employees SET manager_id = 'E101' WHERE employee_id = 'E113';
UPDATE employees SET manager_id = 'E110' WHERE employee_id = 'E111';
UPDATE employees SET manager_id = 'E105' WHERE employee_id IN ('E102','E103','E104','E112','E114');
UPDATE employees SET manager_id = 'E106' WHERE employee_id IN ('E107','E115');
UPDATE employees SET manager_id = 'E108' WHERE employee_id IN ('E109','E116');

-- Leave balances: deterministic per employee index (idempotent).
DO $$
DECLARE
    e RECORD;
    i INT := 0;
BEGIN
    FOR e IN SELECT employee_id FROM employees ORDER BY employee_id LOOP
        INSERT INTO leave_balances (employee_id, leave_type, total, used) VALUES
            (e.employee_id, 'annual', 24, (i % 5) + 1),
            (e.employee_id, 'sick',   12, (i % 3)),
            (e.employee_id, 'wfh',    12, (i % 4))
        ON CONFLICT (employee_id, leave_type) DO NOTHING;
        i := i + 1;
    END LOOP;
END
$$;

-- Leave requests (sample)
INSERT INTO leave_requests (request_id, employee_id, leave_type, start_date, end_date, status, reason) VALUES
    ('LR-0001', 'E102', 'annual', '2026-12-24', '2026-12-26', 'approved', 'Year-end break'),
    ('LR-0002', 'E102', 'sick',   '2026-11-10', '2026-11-11', 'approved', 'Flu'),
    ('LR-0003', 'E103', 'wfh',    '2026-12-15', '2026-12-19', 'pending',  'Remote sprint'),
    ('LR-0004', 'E108', 'annual', '2027-01-05', '2027-01-09', 'pending',  'Family visit'),
    ('LR-0005', 'E115', 'sick',   '2026-10-02', '2026-10-03', 'rejected', 'Unverified'),
    ('LR-0006', 'E110', 'annual', '2027-02-02', '2027-02-06', 'approved', 'Conference')
ON CONFLICT (request_id) DO NOTHING;

-- IT assets
INSERT INTO it_assets (asset_id, employee_id, asset_type, model, serial_number, assigned_at) VALUES
    ('AST-001', 'E102', 'Laptop',   'ThinkPad X1 Carbon', 'SN-LT-102001', '2025-01-15'),
    ('AST-002', 'E102', 'Monitor',  'Dell U2723QE',       'SN-MN-102002', '2025-01-15'),
    ('AST-003', 'E102', 'Phone',    'iPhone 15',          'SN-PH-102003', '2025-01-15'),
    ('AST-004', 'E103', 'Laptop',   'MacBook Pro 14',     'SN-LT-103004', '2025-02-01'),
    ('AST-005', 'E105', 'Laptop',   'ThinkPad T14',       'SN-LT-105005', '2024-11-20'),
    ('AST-006', 'E110', 'Laptop',   'Dell XPS 13',        'SN-LT-110006', '2024-09-10'),
    ('AST-007', 'E108', 'Laptop',   'MacBook Air M2',     'SN-LT-108007', '2025-03-12'),
    ('AST-008', 'E115', 'Phone',    'Samsung S24',        'SN-PH-115008', '2025-05-01'),
    ('AST-009', 'E101', 'Laptop',   'ThinkPad X1 Carbon', 'SN-LT-101009', '2024-08-01'),
    ('AST-010', 'E111', 'Monitor',  'LG 27UN880',         'SN-MN-111010', '2024-09-10')
ON CONFLICT (asset_id) DO NOTHING;

-- Existing helpdesk tickets (idempotency_key set so re-creates resolve to these)
INSERT INTO tickets (employee_id, subject, description, status, idempotency_key, created_at) VALUES
    ('E102', 'VPN connection drops', 'VPN disconnects every 10 minutes.', 'open',      'seed-E102-vpn',  now()),
    ('E103', 'Email signature',      'Need updated email signature.',     'resolved',  'seed-E103-sig',  now() - interval '5 days'),
    ('E108', 'Payroll question',     'Clarify tax deduction.',            'in_progress','seed-E108-pay', now() - interval '2 days'),
    ('E115', 'New monitor request',  'Requesting a second monitor.',      'open',      'seed-E115-mon', now())
ON CONFLICT (idempotency_key) DO NOTHING;
