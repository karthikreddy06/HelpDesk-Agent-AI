# HelpDesk-Agent-AI — Implementation Plan (Phase 0)

> Targets: **internal completion 2026-12-26**, **submission 2026-12-27** (today is 2026-12-23).
> Principle: a *working, demonstrable* assignment beats an overengineered one. Every **mandatory**
> requirement is built and verified **before** any optional enhancement.

---

## Phase 0 — Planning (this phase, done before coding)
Deliverables: the six `docs/` files + `PHASE0_REPORT.md`. ✅ (this turn)

## Phase 1 — Foundations & MCP/Database (Day 1)
**Goal:** synthetic data + a *genuine* MCP server with authorization, proven by tests.
- Repo scaffold: `pyproject.toml`, `docker-compose.yml`, `.env.example`, `Makefile`, CI stub.
- `backend/app/db/schema.sql` + `seed.sql` (16 synthetic employees, mixed roles, leave balances, sample tickets). Least-privilege `helpdesk_app` role.
- `backend/app/mcp/server.py` (official SDK FastMCP): `get_leave_balance`, `get_leave_request_status`, `get_assigned_it_assets`, `get_ticket_status`, `create_ticket` — parameterized SQL + server-bound identity/authz + idempotency.
- `langchain-mcp-adapters` client wiring is deferred to the Phase 3 agent phase.
- **Tests (this phase):** authz allow/deny, SQLi rejection, leave query correctness, assets, ticket create/status/dup prevention, and real stdio/SSE MCP communication — against `embedded-postgres`.
- **Exit criteria:** `make test-mcp` green with real MCP transports; Docker runtime validation remains pending until executed on a Docker machine.

## Phase 2 — RAG ingestion, retrieval, citations (Day 1–2)
- `data/policies/*.md`: 6–8 fictional HR/IT policy docs (leave, WFH, device, security, onboarding, expenses).
- `rag/ingest.py` (chunk + embed `all-MiniLM-L6-v2` + upsert Qdrant with payloads).
- `rag/retrieve.py` (top-k) + `rag/citations.py` (format + validate cited IDs).
- Support Qdrant **local mode** (default when `QDRANT_URL` unset) and **Docker** mode.
- **Tests:** ingest counts, retrieval relevance, citation-ID validity, missing-evidence refusal.
- **Exit:** `make ingest` populates Qdrant; retrieval unit + integration green.

## Phase 3 — LangGraph agent + guardrails + LLM (Day 2–3)
- `agent/state.py`, `agent/graph.py`, `agent/nodes/*` per ARCHITECTURE.md.
- `security/validation.py`, `security/injection.py` (direct+indirect), `security/pii.py`, `security/authz.py`.
- LLM provider abstraction: `langchain-groq` (default) + `langchain-ollama` (offline). **Fail loud if none.**
- **Tests:** classify, guard routing, redaction, indirect-injection neutralization, out-of-domain refusal, unanswerable refusal.
- **Exit:** `make test-agent` green; agent answers policy + employee questions with citations.

## Phase 4 — FastAPI API + Voice (Day 3–4)
- Endpoints from ARCHITECTURE §11; WebSocket optional for streaming.
- `voice/stt.py` (faster-whisper `base.en`), `voice/tts.py` (Piper + edge-tts fallback).
- Voice/text **parity**: transcript reuses `/api/chat` pipeline.
- **Tests:** API schema validation, voice↔text guardrail parity (mocked STT/TTS boundaries + ≥1 real whisper on a fixture if model present), ticket endpoint idempotency via API.
- **Exit:** `make test-api` + `make test-voice` green.

## Phase 5 — React/TS/Vite frontend (Day 4–5)
- Components: ChatView, MessageBubble+CitationChip, IdentitySelector (demo-labeled), MicButton (WAV capture), TicketForm+Confirmation, TracePanel (sanitized), Loading/Error/Refusal.
- Accessible, responsive, minimal animation. Calls FastAPI; plays TTS WAV.
- **Tests:** component render + a11y smoke (Vitest/RTL); build succeeds.
- **Exit:** `npm run build` OK; manual click-through.

## Phase 6 — README, CI, Demo, Verify (Day 5–6, by 12-26)
- `README.md` with **real** sample Q&A: run the 10+ canonical questions via `make sample_qa`, capture **actual** outputs, paste into README (no fabrication).
- `.github/workflows/ci.yml`: lint + unit + mocked + integration (Postgres via service container / embedded-postgres; Qdrant local).
- Loom script rehearsal (<5 min) per DEMO_PLAN.md.
- Final full test run + `docker compose up` smoke on a machine with Docker.
- **Exit:** all mandatory requirements verified; repo public-ready; Loom recorded.

---

## Milestones
| Date | Milestone |
|---|---|
| 12-23 | Phase 0 docs + report |
| 12-24 | Phases 1–2 complete + tests |
| 12-25 | Phases 3–4 complete + tests |
| 12-26 | Phases 5–6 complete; internal verification; dry-run Loom |
| 12-27 | Submission + publish GitHub + final Loom |

## Risk → mitigation per phase
- **No Docker in planning sandbox:** integration tests use `embedded-postgres` + Qdrant local; grader runs compose. (Phase 1–6)
- **Low RAM for local LLM:** default Groq free-tier; Ollama optional. (Phase 3)
- **Whisper CPU latency:** `base.en` + preload; note in demo. (Phase 4)
- **Coqui TTS incompatible:** use Piper/edge-tts. (Phase 4)
- **No silent mock allowed:** app errors loudly without a provider. (Phase 3)

## Fallback options
- Qdrant Docker unavailable → local on-disk mode (already supported).
- Groq key missing → Ollama `qwen2.5:3b` (offline).
- Piper voice missing → edge-tts (online) → pyttsx3 (offline).
- ffmpeg missing → WAV capture/encode in browser + backend (no ffmpeg needed).
