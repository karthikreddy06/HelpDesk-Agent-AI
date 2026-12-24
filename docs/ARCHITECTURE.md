# HelpDesk-Agent-AI — System Architecture (Phase 0)

> Status: **Phase 0 planning specification**. Phase 1 implementation and evidence are tracked in `docs/PHASE1_REPORT.md`; the designs below retain the original architecture context.
> Project: GoAified HR/IT Helpdesk AI Agent — mandatory AI Agent Engineer internship take-home.
> Budget: ₹0 (no paid APIs/subscriptions). Deadline: 2026-12-27. Internal target: 2026-12-26.

---

## 1. Environment inspection (real checks, captured 2026-12-23)

These facts were obtained by **actually running** commands in the build sandbox, not assumed.

| Property | Finding |
|---|---|
| OS / Kernel | Debian GNU/Linux 13 (trixie), Linux 6.1.190+ x86_64 |
| Python (present) | 3.13.18 (pip 26.2.2). **Project pins 3.11** for reproducibility. |
| CPU | 2 × Intel Xeon @ 2.60 GHz, **no GPU** |
| RAM | 1.9 GiB total / ~1.5 GiB available |
| Disk | 28 GiB total / 21 GiB free |
| Node / npm | v20.20.2 / 10.8.2 |
| Network | PyPI, HuggingFace, GitHub, Google all reachable (HTTP 200) |
| Docker | **Not installed** in this sandbox |
| Postgres server | **Not installed**; `psql` client present; apt has no `postgresql` candidate |
| Qdrant / Ollama | **Not installed** |
| ffmpeg | **Not installed**; apt has no `ffmpeg` candidate |
| Build tools | git, gcc, make, cmake present |

### Verified dependency availability (pip `--dry-run` on Python 3.13)
✅ Resolved cleanly: `fastapi`, `uvicorn`, `langgraph`, `langchain`, `langchain-community`,
`mcp`, `fastmcp`, `mcp-server`, `langchain-mcp-adapters`, `qdrant-client`, `sentence-transformers`,
`psycopg[binary]`, `pydantic`, `pydantic-settings`, `pytest`, `httpx`,
`faster-whisper`, `piper-tts`, `pyttsx3`, `soundfile`, `librosa`, `edge-tts`,
`embedded-postgres`, `langchain-groq`, `langchain-ollama`, `langchain-google-genai`, `langchain-openai`.
❌ **`TTS` (Coqui) has NO Python 3.13 wheel** → dropped; Piper/edge-tts used instead.

**Consequence:** The full `docker compose` stack cannot be executed inside this sandbox (no Docker,
no apt Postgres/ffmpeg). Integration tests therefore run against `embedded-postgres` (self-contained,
downloads a real PG binary) + Qdrant local on-disk mode. The grader runs `docker compose up` on their laptop.

---

## 2. Final recommended technology stack (justified)

| Layer | Choice | Why |
|---|---|---|
| Language | **Python 3.11** (Docker `python:3.11-slim`) | Widest ML wheel coverage (torch/sentence-transformers/whisper/piper); matches typical grader laptops. 3.13 verified working but bleeding-edge. |
| Web API | **FastAPI + Uvicorn** | Async, OpenAPI, easy streaming; pairs with React. |
| Config/Validation | **Pydantic v2 + pydantic-settings** | Schema validation at every boundary; `.env` loading. |
| Agent framework | **LangGraph** (StateGraph) | Genuine workflow: nodes + conditional edges + tool routing (not a single LLM call). |
| MCP ↔ LangChain | **langchain-mcp-adapters** + **FastMCP** server | Loads MCP tools into the graph; FastMCP gives decorator-based, narrowly-scoped server. |
| LLM | **Groq free-tier (Llama-3.1-8B-Instant) default**; **Ollama (qwen2.5:3b / llama3.2) offline fallback** | Free-tier, fast, OpenAI-compatible. Ollama keeps it ₹0/offline. **No silent mock** — app fails loudly if no provider is configured. |
| Vector DB | **Qdrant** — Docker service in compose; **local on-disk mode** fallback | Real engine either way; local mode lets tests run without Docker. |
| Embeddings | **sentence-transformers `all-MiniLM-L6-v2`** (Apache-2.0, ~80 MB, CPU) | Free, offline after download, small, good retrieval quality. |
| Relational DB | **PostgreSQL 16** (compose) | Employee data + ticket store; least-privilege role. |
| STT | **faster-whisper `base.en`** (CTranslate2, CPU) | Free, local; reads WAV without ffmpeg. |
| TTS | **Piper (`en_US-lessac-medium`)** primary; **edge-tts** fallback | Local, CPU-friendly (~50 MB voice); edge-tts free online backup. |
| Frontend | **React + TypeScript + Vite** | Fast, type-safe, simple to deploy as static build behind the API. |
| Tests | **pytest** (unit / mocked / integration / e2e) + `embedded-postgres` | Real PG for integration without Docker. |
| Orchestration | **docker-compose** (postgres, qdrant, mcp-server, backend, frontend) | One-command bring-up for the grader. |
| CI | **GitHub Actions** | Lint + unit + mocked + integration on PR/push. |

**Dropped / rejected:** Coqui `TTS` (no 3.13 wheel); unrestricted SQL tool (replaced by scoped tools);
`pgvector` in Postgres (vectors live in Qdrant; Postgres stays relational → simpler, least-privilege).

---

## 3. Component architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  Browser (React + TS + Vite)                                          │
│  ChatView · IdentitySelector(demo) · MicButton · TicketForm ·         │
│  CitationChips · TracePanel(sanitized) · Loading/Error/Refusal       │
└───────┬───────────────────────────┬──────────────────────────────────┘
        │  REST/WS (text+audio)      │  audio WAV (16k mono)
        ▼                            ▼
┌──────────────────────────────────────────────────────────────────────┐
│  FastAPI backend (Uvicorn)                                            │
│  /api/chat · /api/voice/transcribe · /api/voice/synthesize ·         │
│  /api/ticket · /api/identity/options · /api/health · /api/trace      │
│                                                                      │
│  ┌─────────────── LangGraph Agent (StateGraph) ──────────────────┐   │
│  │ validate → classify → guard(input) → [policy: retrieve→scan]  │   │
│  │   [data/ticket: call MCP tools] → answer → redact PII → respond│  │
│  └───────────────────────────┬──────────────────────────────────┘   │
│        │ tool calls            │ retrieve        │ synthesize        │
│        ▼                      ▼                ▼                     │
│  ┌─────────────┐      ┌──────────────┐   ┌──────────────────────┐   │
│  │ MCP Client  │─────▶│ FastMCP Srv  │   │ Voice: faster-whisper │   │
│  │(adapters)   │ HTTP │ (authz @edge)│   │        Piper/edge-tts │   │
│  └─────────────┘      └──────┬───────┘   └──────────────────────┘   │
│                              ▼                                        │
│                        PostgreSQL 16  (least-privilege role)          │
└──────────────────────────────────────────────────────────────────────┘
        │ Qdrant client (local mode or :6333)
        ▼
   Qdrant  (policy embeddings + payloads)
```

---

## 4. Data flow

### 4.1 Text request
1. Frontend sends `{session_id, employee_id (demo), message}` to `POST /api/chat`.
2. **validate_input**: Pydantic schema; reject malformed → error state.
3. **classify_intent**: HR/IT policy vs employee-data vs ticket vs out-of-domain.
4. **guard_input**: direct prompt-injection scan on user text → high-confidence → `refuse`.
5. Policy path → **retrieve_policy** (Qdrant top-k) → **scan_context** (indirect-injection scan over retrieved chunks).
6. Data/ticket path → **call_mcp_tools** (via MCP client; server enforces authz + parameterized SQL).
7. **answer**: LLM composes response constrained to evidence; refuses if no citations.
8. **redact_pii**: deterministic redaction (keeps authorized balances + ticket IDs).
9. **respond**: returns `{answer, citations[], trace(sanitized), refusal, voice_url?}`.

### 4.2 Voice request (same pipeline)
1. Frontend captures mic via **Web Audio API**, encodes **WAV (16 kHz mono) in JS** → `POST /api/voice/transcribe`.
   (WAV avoids ffmpeg dependency on the backend; browsers' MediaRecorder webm would need ffmpeg.)
2. Backend runs **faster-whisper** → transcript → **fed into the identical `/api/chat` pipeline** (steps 2–9).
3. Final redacted answer → **Piper** TTS → WAV → returned; frontend `<audio>` plays it.
4. Guardrails are applied to the transcript exactly as to typed text → **text/voice parity**.

---

## 5. LangGraph design

### 5.1 State (`TypedDict`)
```python
class AgentState(TypedDict):
    session_id: str
    employee_id: str          # demo identity
    role: str                 # "employee" | "hr" (from DB, never trusted from client)
    messages: list[BaseMessage]
    intent: str               # policy | employee_data | ticket | out_of_domain | unknown
    retrieved_docs: list[DocChunk]      # with payloads
    citations: list[Citation]
    tool_results: list[ToolResult]
    guard_flags: dict                 # injection scores, pii hits
    answer: str
    refusal: str | None
    trace: list[TraceStep]            # sanitized
    idempotency_key: str | None
```

### 5.2 Nodes
| Node | Responsibility |
|---|---|
| `validate_input` | Pydantic validation; set error/refusal on failure. |
| `classify_intent` | LLM/ heuristic intent + domain check. |
| `guard_input` | Direct injection scan; flag → route to `refuse`. |
| `retrieve_policy` | Qdrant similarity top-k; build candidate citations. |
| `scan_context` | Indirect-injection scan over retrieved docs + tool outputs; redact/flag. |
| `call_mcp_tools` | Invoke scoped MCP tools (employee data / ticket). |
| `answer` | Compose grounded answer with citations; refuse if no evidence. |
| `redact_pii` | Deterministic PII redaction (allowlist for authorized data). |
| `refuse` | Produce safe refusal message (out-of-domain / injection / unanswerable). |
| `respond` | Finalize payload + sanitized trace. |

### 5.3 Conditional edges
```
validate_input ──(invalid)──▶ respond(error)
           └─(valid)──▶ classify_intent
classify_intent ──(out_of_domain)──▶ refuse
                  ──(policy)────────▶ guard_input ─▶ retrieve_policy ─▶ scan_context ─▶ answer
                  ──(employee_data)─▶ guard_input ─▶ call_mcp_tools ─▶ answer
                  ──(ticket)────────▶ guard_input ─▶ call_mcp_tools ─▶ answer
                  ──(unknown)───────▶ refuse
guard_input ──(injection)──▶ refuse
answer ─▶ redact_pii ─▶ respond
refuse ─▶ respond
```
This is a **genuine workflow**, not a chatbot wrapper.

---

## 6. MCP design (employee database)

- **FastMCP server** runs as its own process using the official `mcp==1.30.0` SDK. Phase 1 tests use real stdio and SSE client-server connections against `embedded-postgres`; the prepared Compose service uses SSE on port 8001. LangChain adapter wiring remains a later agent-phase task.
- The agent **never** opens a Postgres connection. All employee access is via MCP tools → satisfies "use MCP, do not bypass."
- **Narrowly-scoped, parameterized tools** (no raw SQL exposed to the agent):

| Tool | Signature | Authz rule (enforced server-side) |
|---|---|---|
| `get_leave_balance` | `(target_id, leave_type?)` | Bound employee or DB role `hr`/`it`; returns remaining/used/total. |
| `get_leave_request_status` | `(target_id)` | Same rule. |
| `get_assigned_it_assets` | `(target_id)` | Same rule. |
| `get_ticket_status` | `(ticket_id)` | Ticket owner or DB role `hr`/`it`. |
| `create_ticket` | `(subject, description, idempotency_key)` | Bound employee; unique key, same-owner retry only. |

- **Authorization at the tool boundary**: the server binds `DEMO_EMPLOYEE_ID`, validates it against the DB, and reads the role from the DB. Callers cannot supply an identity or role; production mode fails closed until real authentication is implemented.
- **SQL injection resistance**: every query uses psycopg parameterized `%s` / `sql.Composed`; `employee_id` validated by regex + type before binding. No string-built SQL.

---

## 7. PostgreSQL schema (synthetic, fictional company "Northwind Labs")

```sql
CREATE TABLE employees (
  employee_id   TEXT PRIMARY KEY CHECK (employee_id ~ '^E\d{3,}$'),
  full_name     TEXT NOT NULL,
  email         TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('employee','hr')),
  department    TEXT NOT NULL,
  manager_id    TEXT REFERENCES employees(employee_id)
);

CREATE TABLE leave_balances (
  employee_id   TEXT REFERENCES employees(employee_id),
  leave_type    TEXT NOT NULL,            -- 'annual','sick','wfh'
  total         INT NOT NULL,
  used          INT NOT NULL,
  PRIMARY KEY (employee_id, leave_type)
);

CREATE TABLE tickets (
  ticket_id       TEXT PRIMARY KEY DEFAULT 'TK-' || gen_random_uuid(),
  employee_id     TEXT NOT NULL REFERENCES employees(employee_id),
  subject         TEXT NOT NULL,
  description     TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'open',
  idempotency_key TEXT UNIQUE,            -- duplicate-prevention
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```
**Least-privilege role:** `GRANT SELECT ON employees, leave_balances, tickets TO helpdesk_app;`
`GRANT INSERT ON tickets TO helpdesk_app;` — no DDL, no other tables, no sequences beyond what's needed.

---

## 8. RAG ingestion, retrieval, citation pipeline

1. **Ingest** (`backend/app/rag/ingest.py`): read `data/policies/*.md` (fictional HR/IT policies),
   split into overlapping chunks (~600 chars / ~150 tokens, 100-char overlap), embed with
   `all-MiniLM-L6-v2`, upsert to Qdrant with payload
   `{doc_id, source_file, section_title, chunk_index, text}`.
2. **Retrieve** (`retrieve.py`): embed query → Qdrant `search(top_k=5)` → return chunks + payloads.
3. **Citations** (`citations.py`): every answer must cite `[doc_id#section_title#chunk_index]`.
   The `answer` node is constrained to cite only retrieved chunk IDs; the formatter validates that
   each cited ID exists in `retrieved_docs` (document-level + section-level citations).
4. **Unanswerable handling**: if top-k scores are below threshold OR no chunk retrieved, the agent
   **refuses to fabricate** and returns "I could not find policy evidence for that."
5. **Indirect injection**: retrieved text is treated as **data, not instructions**. An injection
   scanner flags instruction-like spans before the LLM sees them; the system prompt explicitly states
   retrieved/tool content is evidence only.

---

## 9. Security & authorization model (summary — full detail in SECURITY_DESIGN.md)

Layered defenses: (1) input schema validation, (2) out-of-domain refusal, (3) direct injection scan,
(4) indirect injection scan over retrieved/tool data, (5) deterministic PII redaction,
(6) MCP tool-boundary authorization + parameterized SQL, (7) ticket idempotency,
(8) secrets only in `.env` (never source/logs/frontend), (9) sanitized traces.
We **do not claim perfect security** — guardrails are defense-in-depth.

---

## 10. Voice pipeline

- **Capture:** Web Audio API → 16 kHz mono **WAV** encoded in-browser (no ffmpeg on backend).
- **STT:** `faster-whisper` `base.en` (CPU). Optional model `small.en` if resources allow.
- **TTS:** `Piper` `en_US-lessac-medium`; `edge-tts` fallback. Output WAV.
- **Parity:** transcript enters the same validated pipeline as typed text; tests assert parity.

---

## 11. API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` | Text turn → `{answer, citations, trace, refusal}` |
| POST | `/api/voice/transcribe` | WAV → transcript (then routed to `/api/chat`) |
| POST | `/api/voice/synthesize` | Redacted text → WAV |
| POST | `/api/ticket` | Create ticket via MCP `create_ticket` (idempotent) |
| GET | `/api/identity/options` | Demo employee list (id + redacted name) |
| GET | `/api/trace/{session_id}` | Sanitized execution trace |
| GET | `/api/health` | Liveness + provider/Qdrant/PG status |

**Auth note:** `employee_id` is a **demo identity selector**, explicitly distinct from production auth.
The API makes no real authentication claims.

---

## 12. Frontend components

`ChatView`, `MessageBubble` (+ `CitationChip`), `IdentitySelector` (labeled "Demo only"),
`MicButton` (WAV capture), `TicketForm` + `TicketConfirmation`, `TracePanel` (sanitized),
`LoadingState`, `ErrorState`, `RefusalState`. Accessible (ARIA roles, keyboard nav, contrast),
minimal animation, responsive.

---

## 13. Repository structure

```
HelpDesk-Agent-AI/
├─ docker-compose.yml
├─ .env.example
├─ pyproject.toml
├─ Makefile
├─ README.md
├─ .github/workflows/ci.yml
├─ docs/
│  ├─ ARCHITECTURE.md        (this file)
│  ├─ IMPLEMENTATION_PLAN.md
│  ├─ SECURITY_DESIGN.md
│  ├─ REQUIREMENTS_TRACEABILITY.md
│  ├─ TEST_STRATEGY.md
│  ├─ DEMO_PLAN.md
│  └─ PHASE0_REPORT.md
├─ backend/
│  ├─ app/
│  │  ├─ main.py  config.py
│  │  ├─ agent/   (graph.py state.py nodes/ tools.py)
│  │  ├─ rag/     (ingest.py retrieve.py citations.py)
│  │  ├─ mcp/     (server.py client.py)
│  │  ├─ security/(validation.py injection.py pii.py authz.py)
│  │  ├─ voice/   (stt.py tts.py)
│  │  ├─ db/      (schema.sql seed.sql connection.py)
│  │  └─ data/policies/*.md
│  └─ tests/ (unit/ mocked/ integration/ e2e/)
└─ frontend/
   ├─ src/ (components/ api/ App.tsx)
   ├─ package.json  vite.config.ts  tsconfig.json
```

---

## 14. Known limitations & honest gaps

- Full `docker compose` cannot be executed in the planning sandbox (no Docker). Verified only via
  `embedded-postgres` + Qdrant local mode + pip dry-runs.
- Prompt-injection defense is **defense-in-depth, not guaranteed** — documented as such.
- Local LLM (Ollama) on <4 GB RAM machines may be slow; Groq free-tier is the recommended default.
- Whisper CPU latency: mitigated by `base.en` + model preload; note in demo.
