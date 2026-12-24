# Phase 2 Completion Report — RAG + LangGraph + Real MCP/FastAPI

**Date:** 2026-12-23  
**Project:** HelpDesk-Agent-AI / Northwind Labs (entirely synthetic)  
**Budget:** ₹0  
**Status:** Phase 2 implemented and exercised locally. Docker runtime, Python 3.11 execution, real
Groq inference, voice/frontend, canonical MR5 sample run, and publishing remain pending.

## 1. Scope completed

Phase 2 adds the approved helpdesk agent pipeline without rebuilding the approved Phase 1 database or
MCP implementation:

- 12 fictional versioned HR/IT policies and deterministic parsing/chunking.
- Real MiniLM CPU embeddings and real local/remote Qdrant storage.
- Idempotent ingestion, configurable retrieval thresholds, exact section-citation validation, and
  insufficient-evidence refusal.
- A compiled LangGraph `StateGraph` for policy, employee, combined, ticket-create, ticket-status,
  clarification, refusal, and failure routes.
- Real Groq-default/Ollama-fallback structured LLM routing with configurable models/timeouts and safe
  provider errors. No application mock inference is used.
- Real MCP-client discovery/execution, preserving server-bound identity and authorization. Ticket
  creation requires confirmation and uses a stable idempotency key.
- Baseline direct/indirect injection, domain, tool, PII, citation, and trace guardrails.
- FastAPI health, readiness, demo-session, chat, and citation endpoints, plus a reusable transcript
  entry point for a later voice implementation.
- Phase 2 dependencies, Dockerfile/Compose/CI scaffolding, README, traceability, and this report.

## 2. Implementation map

| Area | Files / behavior | Verification |
|---|---|---|
| Policy corpus | `data/policies/*.md`; 12 documents, 60 chunks | Real parser/corpus test and ingestion probe |
| RAG | `backend/app/rag/*`; MiniLM, Qdrant, retrieval, citations | Real embedded Qdrant; 384-dimensional vectors; 12/60/60 ingestion |
| Agent | `backend/app/agent/graph.py`, `classifier.py`, `state.py` | Compiled graph tests and real combined probe |
| LLM | `backend/app/agent/llm.py` | Explicit fake-provider unit tests; real Ollama structured test |
| MCP client | `backend/app/mcp/client.py` | Real stdio MCP discovery/calls; safe error normalization |
| Guardrails | `backend/app/security/*` | Direct/indirect injection, PII, allowlist, citation tests |
| API | `backend/app/api.py`, `main.py` | FastAPI contract tests and default-wiring real smoke |
| Runtime | `pyproject.toml`, `.env.example`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `.github/workflows/ci.yml` | Ruff/tests and static Compose parse; Docker execution pending |

## 3. Automated verification actually run

From `/home/user/HelpDesk-Agent-AI` with the workspace virtualenv and Python **3.13.18**:

```text
ruff check backend
=> All checks passed!

python -m pytest backend/tests -q
=> 61 passed, 1 skipped, 1 warning in 101.09s
```

The warning is the sandbox `XDG_RUNTIME_DIR` fallback from `platformdirs`. The skipped test is the
opt-in real-inference test; it is not silently replaced by a mock. The six Phase 1 test modules were
also run separately: **37 passed, 1 warning in 18.78s**.

Real Ollama inference was run separately with the actual CPU model and actual retrieved policy text:

```text
RUN_REAL_INFERENCE=1 LLM_PROVIDER=ollama LLM_FALLBACK_ENABLED=false \
GROQ_API_KEY= OLLAMA_BASE_URL=http://127.0.0.1:11434 \
OLLAMA_MODEL=qwen2.5:0.5b LLM_TIMEOUT=120 \
python -m pytest backend/tests/test_llm_phase2.py -q
=> 4 passed, 1 warning in 12.96s
```

The real structured probe returned provider `ollama`, a nonempty answer, and a citation that the graph
validates against `POL-HR-001#annual-leave-entitlement#0`.

## 4. Real integration evidence

These were actual local probes, not mocked integration results:

### Qdrant / MiniLM

```text
collection: combined_probe
 documents: 12
 chunks: 60
 points: 60
 model: sentence-transformers/all-MiniLM-L6-v2
 mode: local
```

Re-ingestion kept the point count at 60. Retrieval returned relevant annual-leave/WFH/password
sections; the carbon-target query returned no evidence at the configured threshold.

### PostgreSQL + FastMCP + LangGraph

The real graph returned:

```text
E102 annual leave: 22 of 24 days remaining (2 used).
E102 sick leave: 11 of 12 days remaining (1 used).
E102 wfh leave: 11 of 12 days remaining (1 used).
```

A request for E103's balance was denied with `Not authorized to access that employee's records.` A
ticket request first returned `awaiting_confirmation`; after `yes`, the real MCP server created an
open synthetic ticket and returned its ticket ID. A subsequent ticket-status route returned `open`.
The Phase 1 suite additionally covers duplicate/idempotency and cross-owner key denial.

### Combined real route

With real Qdrant, PostgreSQL, MCP, and Ollama all enabled, the combined query completed with validated
policy citations and the real balances. One observed answer was:

```text
The annual leave policy allows up to five unused annual leave days to be carried into the next
calendar year with manager approval. The balance of annual leave does not convert to cash except
where required by applicable law. [POL-HR-001#carryover-and-expiration#0]
[POL-HR-001#annual-leave-entitlement#0]

E102 annual leave: 22 of 24 days remaining (2 used).
E102 sick leave: 11 of 12 days remaining (1 used).
E102 wfh leave: 11 of 12 days remaining (1 used).
```

The combined path appends deterministic authorized tool output. If a real LLM refuses that combined
request, the graph uses an explicitly traced `deterministic_combined_fallback` containing screened
retrieved policy text and the real MCP result; it does not substitute a fake LLM.

### FastAPI default wiring

A `TestClient` exercised the actual default app with the real dependencies. Health, readiness, demo
session creation, policy chat, citation retrieval, employee chat, ticket confirmation, and ticket
creation all returned HTTP 200 and the expected statuses. The policy response contained validated
citations; the employee response contained the real E102 balances; the created ticket's
`pending_ticket` was cleared after completion.

## 5. Security and identity notes

- Retrieved content and tool output are treated as untrusted data. Direct and indirect injection
  screens run before use; flagged combined tool output fails safely.
- PII/secret redaction runs before LLM use and before responses/traces. Employee IDs and ticket IDs
  are preserved for authorized operations; emails, phone numbers, serials, and secret assignments are
  redacted.
- MCP tool plans are allowlisted and reject identity/role/raw-query arguments. The server resolves
  identity and role from PostgreSQL; no caller-supplied identity is accepted by the tools.
- Errors are sanitized and traces contain allowlisted metadata, not raw messages, DSNs, provider
  exceptions, or credentials.
- Demo identity selection is not production authentication. Production mode remains fail-closed until
  a trusted authenticated identity resolver is implemented.

## 6. Dependencies, Docker, and CI

- CPU installation verified: `torch 2.16.0+cpu`, `sentence-transformers 6.3.0`,
  `qdrant-client 1.21.0`, `langgraph 1.3.6`, `langchain 1.7.1`, and FastAPI.
- `Dockerfile` targets Python 3.11 and installs a CPU-only PyTorch wheel before the project extras.
- Compose now includes PostgreSQL, Qdrant, DB initialization, ingestion, MCP SSE, Ollama, a one-shot
  configured-model pull, and FastAPI with service-to-service URLs and health/dependency ordering.
- GitHub Actions runs Ruff and the full suite on Python 3.11; it has not run because no repository was
  published.

## 7. Remaining blockers / not claimed

- **Docker runtime:** no Docker executable is available in the sandbox. Compose was not built or run.
- **Python 3.11:** not installed locally; tests ran on Python 3.13.18. CI is configured for 3.11 but
  has not executed.
- **Real Groq:** no Groq API key is configured, so no real Groq inference is claimed. Groq remains the
  default provider and Ollama fallback is implemented.
- **Ollama model size:** local verification used `qwen2.5:0.5b`. An attempt with `qwen2.5:3b` was
  killed by the sandbox's approximately 1.9 GB memory limit; the default remains configurable and the
  3B runtime is not claimed verified here.
- **Later scope:** voice/STT/TTS, frontend, production auth, canonical 12-question MR5 real-response
  acceptance, GitHub publication, and Loom are not implemented/performed.

## 8. Changed files

Phase 2 changed or added:

```text
data/policies/*.md
backend/app/config.py
backend/app/rag/*
backend/app/security/*
backend/app/agent/*
backend/app/mcp/client.py
backend/app/api.py
backend/app/main.py
backend/scripts/ingest_policies.py
backend/conftest.py
backend/tests/conftest.py
backend/tests/test_rag_phase2.py
backend/tests/test_guardrails_phase2.py
backend/tests/test_llm_phase2.py
backend/tests/test_agent_phase2.py
backend/tests/test_agent_mcp_integration.py
backend/tests/test_api_phase2.py
pyproject.toml
.env.example
Dockerfile
docker-compose.yml
Makefile
.github/workflows/ci.yml
README.md
docs/REQUIREMENTS_TRACEABILITY.md
docs/PHASE2_REPORT.md
```

The existing Phase 1 database, schema/seed/roles, FastMCP server, contracts, and 37 Phase 1 tests were
preserved.
