# Phase 1 Completion Report — DB + Genuine MCP Foundation

**Date:** 2026-12-23  
**Project:** HelpDesk-Agent-AI / Northwind Labs (entirely synthetic)  
**Budget:** ₹0  
**Status:** Phase 1 code and integration verification complete; Docker runtime validation pending.

## 1. Scope completed

Phase 1 delivered the repository foundation, real PostgreSQL schema/seed/roles, and a standalone
FastMCP server with scoped tools and server-side authorization. Phase 0's six planning documents and
report remain in `docs/`. No RAG pipeline, voice interface, frontend, LangGraph agent, or real LLM
inference was built in this phase, as required by scope control.

## 2. Deliverables and evidence

| Deliverable | Status | Evidence |
|---|---|---|
| Repo scaffold, Python 3.11 target, config, sanitized logging | Implemented | `pyproject.toml`, `.gitignore`, `.env.example`, `backend/app/config.py`, `backend/app/logging.py` |
| Dockerfiles / Compose / Makefile / README / CI | Prepared | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `Makefile`, `README.md`, `.github/workflows/ci.yml` |
| PostgreSQL `Northwind Labs` DB | Implemented and tested | Six tables in `backend/app/db/schema.sql`; 16 fictional employees E101–E116 including E102; FK/check constraints; idempotent `init.py` + `seed.sql` |
| Least-privilege DB roles | Implemented and tested | `roles.sql`; `helpdesk_ro` SELECT only; `helpdesk_app` SELECT + ticket INSERT/UPDATE only; passwords supplied by environment, not committed |
| Standalone FastMCP server | Implemented and tested | `backend/app/mcp/server.py`, official `mcp==1.30.0` `FastMCP`; stdio and SSE transports |
| Scoped typed tools | Implemented and tested | `get_leave_balance`, `get_leave_request_status`, `get_assigned_it_assets`, `get_ticket_status`, `create_ticket`; Pydantic contracts in `contracts.py` |
| MCP-only DB boundary | Implemented | No raw-SQL tool; no agent/DB bypass; all data access is behind the MCP service |
| Authorization at MCP boundary | Implemented and tested | Server-bound `DEMO_EMPLOYEE_ID`; role read from DB; no caller `requesting_id`/role; own-only employee access; HR/IT scoped access; production mode fails closed |
| SQLi / invalid IDs / sanitization | Implemented and tested | Parameterized SQL, regex/allowlist validation, safe MCP errors, redacting logs |
| Ticket idempotency | Implemented and tested | Unique key + `ON CONFLICT`; same-owner retry returns original ticket; cross-owner key use is denied |
| Integration tests | Implemented and passing | **37 passed** against fresh real embedded PostgreSQL; real FastMCP stdio and SSE client-server tests; no SQLite or DB/MCP mocks |
| Docker runtime | **Pending** | Docker is unavailable in this sandbox (`docker: command not found`); Compose was not executed |
| Phase report / traceability | Implemented | This file and `docs/REQUIREMENTS_TRACEABILITY.md` |

## 3. Verification actually run

Commands run from the repository root with the workspace virtualenv:

```text
make lint
=> .venv/bin/ruff check backend
=> All checks passed!

make test
=> 37 passed, 1 warning in 16.25s
```

The warning is the sandbox's `XDG_RUNTIME_DIR` fallback from `platformdirs`; it does not affect the
tests. The tests use `embedded-postgres==18.6.3`, which starts a real PostgreSQL binary in a fresh
temporary data directory for each pytest session. The MCP tests launch real server subprocesses and
use the official MCP client over stdio; a separate test exercises real SSE transport.

The sandbox's Python is **3.13.18**. The project and Dockerfile target **Python 3.11**, and CI is
configured for 3.11, but a Python 3.11 test run was not available in this sandbox. This distinction
is intentional; no Python 3.11 execution result is claimed.

## 4. Security boundary

Phase 1 demo identity is **not authentication**. `DEMO_EMPLOYEE_ID` is selected by the server
operator, and the employee role is fetched from PostgreSQL during authorization. Tool schemas and
the strict FastMCP boundary reject caller-supplied identity/role fields. `APP_ENV=production` refuses
to use the demo identity until a trusted authenticated-session identity resolver is implemented.

All data is fictional. DSNs and role passwords are environment-provided; `.env` is ignored and
`.env.example` contains placeholders only. Data queries are parameterized; the one-time `ALTER ROLE`
password DDL uses psycopg-safe literal quoting because PostgreSQL does not accept bind parameters for
that administrative statement. Raw database exceptions and credentials are not returned to MCP
clients, and logging redacts passwords, emails, and phone numbers.

## 5. Pending / not claimed

- **Docker/Compose runtime validation:** pending on a machine with Docker. Healthchecks and service
  ordering are prepared, but no successful Compose run is claimed.
- **Python 3.11 local execution:** pending; CI is configured for it, but not run here.
- **GitHub Actions execution / GitHub publication:** not performed; the user requested no publication
  yet.
- **Full agent capabilities:** RAG/citations, LangGraph, real Groq/Ollama inference, guardrails,
  FastAPI, voice, frontend, and canonical sample Q&A remain for later phases.
- **Production authentication:** not implemented; demo mode must not be exposed as production auth.

## 6. Dependency decision

The final foundation uses the official MCP SDK's native `FastMCP` from `mcp==1.30.0`, not the separate
`fastmcp` shim package. This avoids the cross-version FastMCP/MCP 2.x incompatibility encountered
while scaffolding and is exercised by the passing stdio and SSE tests.
