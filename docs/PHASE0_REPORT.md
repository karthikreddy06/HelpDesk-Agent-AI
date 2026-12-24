# HelpDesk-Agent-AI — Phase 0 Report

**Role:** Senior AI Architect / Agent Engineer / Security Engineer / Technical Lead
**Date:** 2026-12-23 | **Internal target:** 2026-12-26 | **Deadline:** 2026-12-27
**Budget:** ₹0 (no paid APIs/subscriptions)

---

## 1. Environment inspection results (real checks)
- **OS:** Debian 13 (trixie), Linux 6.1.190 x86_64. **Python 3.13.18** present (project pins **3.11**).
- **Hardware:** 2× Intel Xeon @2.60 GHz, **no GPU**, 1.9 GiB RAM, 21 GiB free disk.
- **Tooling:** Node 20 / npm 10; git, gcc, make, cmake, `psql` client present.
- **Missing in this sandbox:** Docker, Postgres server, Qdrant, Ollama, ffmpeg; apt has no `postgresql`/`ffmpeg` candidate.
- **Network:** PyPI, HuggingFace, GitHub, Google all reachable (HTTP 200).
- **Dependency resolution (pip `--dry-run`, Python 3.13):** ✅ core+agent stack, MCP adapters, voice (minus Coqui), `embedded-postgres`, all LLM bindings. ❌ **Coqui `TTS` has no 3.13 wheel** → dropped.

## 2. Final recommended technology stack
Python 3.11 · FastAPI+Uvicorn · Pydantic v2 · **LangGraph** · FastMCP + langchain-mcp-adapters ·
**Groq free-tier (default) + Ollama (offline fallback)** · **Qdrant (Docker + local-mode fallback)** ·
sentence-transformers `all-MiniLM-L6-v2` · PostgreSQL 16 (least-privilege) · faster-whisper `base.en` ·
**Piper (+ edge-tts fallback)** · React+TS+Vite · pytest (+ embedded-postgres) · docker-compose · GitHub Actions.
Rejected: Coqui TTS (no 3.13 wheel), raw-SQL MCP tool (replaced by scoped tools), pgvector (vectors stay in Qdrant).

## 3. Architecture summary
Genuine **LangGraph StateGraph** (validate→classify→guard→retrieve/scan→call MCP tools→answer→redact→respond)
with conditional edges and a refuse branch. Employee data is reached **only** through a **FastMCP server**
(querying PostgreSQL with parameterized SQL + server-side authz + idempotent ticketing) — the agent never
touches the DB directly. Policies are embedded into **Qdrant** with doc+section payloads; answers carry
validated citations. Voice reuses the identical pipeline (WAV capture → faster-whisper → same graph → Piper).
Layered security: input validation, out-of-domain refusal, direct+indirect injection scanning, deterministic
PII redaction (keeping authorized balances + ticket IDs), authz at the tool boundary, secret hygiene, sanitized
traces. We explicitly **do not claim perfect security**.

## 4. Requirement coverage
All 10 mandatory (MR1–MR10) and 18 engineering (ER1–ER18) requirements are mapped to design components,
tests, and acceptance criteria in `REQUIREMENTS_TRACEABILITY.md`. Every mandatory requirement is scheduled
for implementation + verification in Phases 1–6 **before** any optional work.

## 5. Identified risks and blockers
- **This sandbox cannot run `docker compose`** (no Docker/apt Postgres). → Integration tests use
  `embedded-postgres` + Qdrant local mode; grader runs the full compose stack. (Verified feasible.)
- **No GPU / 1.9 GiB RAM** → default to Groq free-tier; Ollama optional; small models only.
- **Coqui TTS incompatible with 3.13** → Piper/edge-tts.
- **Real LLM required (no silent mock)** → app fails loudly without a provider; grader supplies a free key or runs Ollama.
- **Prompt-injection is defense-in-depth, not guaranteed** → documented honestly.
- **Whisper CPU latency** → `base.en` + preload; noted for demo.

## 6. Estimated resource requirements
- RAM: ~1.5–2 GiB (backend + Qdrant local + MCP + whisper model). Disk: ~5 GiB.
- Downloads (free): MiniLM ~80 MB, whisper base ~140 MB, Piper voice ~50 MB; LLM via API (no local download) or Ollama 3B ~2 GB.
- CPU-only; no NVIDIA GPU needed.

## 7. Files created (this phase)
- `docs/ARCHITECTURE.md`
- `docs/SECURITY_DESIGN.md`
- `docs/IMPLEMENTATION_PLAN.md`
- `docs/REQUIREMENTS_TRACEABILITY.md`
- `docs/TEST_STRATEGY.md`
- `docs/DEMO_PLAN.md`
- `docs/PHASE0_REPORT.md` (this file)

## 8. Recommended next implementation phase
**Phase 1** (foundations + MCP/DB): scaffold repo, `docker-compose.yml`, `.env.example`, Postgres
schema/seed (synthetic "Northwind Labs"), FastMCP server with scoped tools + server-side authz +
idempotency, and `embedded-postgres`-backed integration tests. This de-risks the hardest "genuine MCP"
requirement first.

## 9. Decisions requiring your attention
1. **LLM path** (confirmed): Groq + Ollama, Groq default. ✅ *Action: provide a free Groq key in `.env`, or run Ollama locally.*
2. **Qdrant** (confirmed): Docker + local-mode fallback. ✅
3. **Python** (confirmed): pin 3.11. ✅
4. **TTS** (confirmed): Piper + edge-tts fallback. ✅
5. **Open item:** Will you supply a **free Groq (or Gemini) API key** for the demo, or run **Ollama** locally?
   The app will not run without a real LLM (by design — no silent mock).
6. **Open item:** For the Loom, do you want me to also prepare the GitHub repo scaffolding (README stub,
   CI workflow) now, or wait until Phase 6? (No publish will occur without your go-ahead.)

---
*All environment facts and dependency checks above were produced by actually executing commands in the
build sandbox; no capabilities, benchmarks, or test results have been fabricated.*
