# Migration Handoff — HelpDesk-Agent-AI

**Written:** 2026-12-24 (UTC)
**Reason for migration:** the hosted sandbox has ~1.98 GB RAM. Full-stack runs that combine the
real speech models, the real MiniLM/torch embedder and real Ollama inference were repeatedly
terminated by the OOM killer (exit code 137). The sandbox filesystem also failed once
(`transport endpoint is not connected`). Work is moving to a local Codex environment with more
memory.
**State at handoff:** Phase 0–3 complete and approved. Phase 4 approximately 70 % complete.
Phases 5–7 not started.

---

## 1. What exists and is verified

### Phases 0–3 (approved baseline — unchanged by this session)

| Area | Status | Evidence |
|---|---|---|
| PostgreSQL schema, least-privilege roles, synthetic seed | Verified | `backend/app/db/*`, `test_db_init`, `test_authz` |
| Real FastMCP server (stdio + SSE) with server-bound identity | Verified | `backend/app/mcp/*`, `test_mcp_server`, `test_mcp_sse` |
| 12 fictional policies, 60 chunks, real Qdrant + MiniLM | Verified | `data/policies/*`, `backend/app/rag/*`, `test_rag_phase2` |
| Compiled LangGraph pipeline (policy/employee/combined/ticket/clarify/refuse) | Verified | `backend/app/agent/*`, `test_agent_phase2` |
| Guardrails: injection, PII, allowlist, citation validation, safe errors | Verified | `backend/app/security/*`, `test_security*`, `test_guardrails_phase2` |
| FastAPI chat/session/citations/readiness | Verified | `backend/app/api.py`, `test_api_phase2` |
| Security hardening (Phase 3) | Verified | `docs/PHASE3_REPORT.md`; `test_security_phase3.py` = 71 passed |
| Canonical 12-question real run (MR5) | Verified | `docs/SAMPLE_QA_PHASE3.md`, summarised in `README.md` |

Phase 3 recorded total: **132 passed, 1 skipped**. Not re-run in this session (see §2).

### Phase 4 work completed in this session

| Item | File | Status |
|---|---|---|
| Real CPU speech-to-text (faster-whisper `base.en`, int8) | `backend/app/voice/stt.py` | Implemented, tested with real model |
| Real local Piper TTS (`en_US-lessac-medium`) + explicit opt-in `edge-tts` fallback | `backend/app/voice/tts.py` | Piper implemented + verified; **edge-tts unverified** |
| Audio decode/validation (format, size, duration, silence, corruption, in-memory, temp-file cleanup) | `backend/app/voice/audio.py` | Implemented, tested |
| Voice → existing `ChatService` → speech pipeline, bounded in-memory audio store | `backend/app/voice/pipeline.py` | Implemented, tested |
| Memory release helper (`malloc_trim`, RSS probe) | `backend/app/voice/memory.py` | Implemented; fixed real OOM kills |
| Voice settings (STT/TTS/limits/sequential mode) | `backend/app/config.py` | Implemented |
| Voice endpoints `/api/voice/status|transcribe|speak|audio/{id}|chat` | `backend/app/api.py` | Implemented, tested via `TestClient` |
| 31 voice tests using **real** STT and TTS (no mocked speech) | `backend/tests/test_voice_phase4.py` | **31 passed in 61.40 s** |
| End-to-end voice evidence runner (6 scenarios) | `backend/scripts/voice_demo.py` | Written; **run incomplete** (see §3) |

### Defects found and fixed this session (all real, none speculative)

1. **`backend/conftest.py` booted embedded PostgreSQL for every test session** (autouse fixture),
   costing ~150 MB even for pure unit/voice tests, which contributed to OOM kills. The autouse
   fixture now inspects the collected tests and only starts PostgreSQL when a database fixture
   (`app_dsn`, `super_dsn`, `embedded_pg`, `database_credentials`) is actually requested. No test
   assertion was changed; DB groups still pass (19 passed).
2. **`VoiceService` ignored its own settings** — its `stt`/`tts` properties fell back to
   module-level singletons built from global settings, so `tts_provider="disabled"` was silently
   ignored and `/api/voice/speak` returned 200 instead of 503. Fixed: engines are constructed from
   the service's own settings.
3. **Model unload did not return memory to the OS.** Dropping a Whisper/Piper model left resident
   memory high because glibc retained the arenas, so repeated load/unload cycles grew RSS until
   the process was killed (exit 137). Fixed with explicit `del` + `gc.collect()` +
   `malloc_trim(0)` in `app/voice/memory.py`, used by `stt.unload()`, `tts.unload()` and
   `rag.embeddings.reset_embedder()`. Measured effect: voice module went from being OOM-killed at
   test 28 to **31 passed**, with RSS dropping 220 MB on release.
4. **`faster-whisper 1.2.1` is incompatible with `av 19.1.0`** (`av.open(..., metadata_errors=)`
   was removed). Worked around by decoding audio ourselves with PyAV in `voice/audio.py` and
   passing 16 kHz mono float32 arrays to Whisper — which the validation requirements needed anyway.

---

## 2. Test results actually observed

Run in this sandbox on Python **3.13.18**, `/home/user/HelpDesk-Agent-AI/.venv`:

```text
ruff check backend                                    -> All checks passed!
test_voice_phase4.py                                 -> 31 passed, 1 warning in 61.40s
test_security + test_guardrails_phase2 + test_api_phase2
  + test_llm_phase2 + test_agent_phase2              -> 27 passed, 1 skipped, 1 warning in 5.88s
test_security_phase3.py                              -> 71 passed, 1 warning in 5.92s
test_authz + test_tickets + test_db_init             -> 19 passed, 1 warning in 0.90s
```

**Not re-run this session** (last verified in Phase 3, see `docs/PHASE3_REPORT.md`):
`test_rag_phase2` (3 passed), `test_mcp_server` + `test_agent_mcp_integration` (11 passed),
`test_mcp_sse` (1 passed), the canonical 12-question run, and the opt-in real Ollama inference
test. Re-run them locally before claiming a combined total.

Manual verification performed with real models (no mocks):

- Piper synthesized *"What is the annual leave policy at Northwind Labs?"* → decoded with PyAV →
  real `faster-whisper base.en` → transcript: `What is the annual leave policy at Northwind Labs?`
  (exact match).

---

## 3. Incomplete work and known defects

1. **The full-stack voice evidence run did not finish.** `backend/scripts/voice_demo.py` ran
   partially before the sandbox was stopped. `docs/voice/` currently contains only:
   `01_policy_question_question.wav`, `01_policy_question_reply.wav`,
   `01_policy_question_response.json`, `02_spoken_injection_question.wav`.
   What that partial run proves and does **not** prove:
   - Real STT worked: transcript was exactly *"What is the annual leave policy at Northwind Labs?"*
   - The transcript reached the real LangGraph pipeline, which retrieved **5 real chunks** from
     Qdrant (`retrieve_policy`, `chunks: 5`) and then failed **safely** with
     `llm_unavailable` — the local Ollama process had died under memory pressure. Status was
     `failed`, message *"The AI answer service is unavailable. Configure Groq or Ollama; no answer
     was generated."*
   - Real TTS still produced a spoken reply (`01_policy_question_reply.wav`, 248,876 bytes).
   - It does **not** prove a successful spoken policy answer. Re-run locally.
2. **No `docs/PHASE4_REPORT.md` exists yet.** Do not claim Phase 4 complete until the end-to-end
   run finishes.
3. **Not updated for voice:** `.env.example` (no `STT_*`/`TTS_*`/`VOICE_*` variables),
   `Dockerfile` and `docker-compose.yml` (no voice models, no ffmpeg/system deps),
   `pyproject.toml` (`phase4` extra lists `faster-whisper`, `piper-tts`, `edge-tts` but not
   `python-multipart` or an `av` bound), `docs/REQUIREMENTS_TRACEABILITY.md`, `README.md`.
4. **edge-tts fallback is implemented but unverified** (network service, disabled by default via
   `TTS_EDGE_ENABLED=false`).
5. **Observed latency:** one grounded answer from Ollama `qwen2.5:0.5b` took ~108 s in this
   sandbox. Expect much better on a local machine with more RAM.
6. **Phases 5, 6 and 7 have not been started.** There is no `frontend/` directory, no Phase 6
   audit, no `LOOM_DEMO_SCRIPT.md`, no `SUBMISSION.md`, no `FINAL_REPORT.md`.
7. **No Git repository exists** in this workspace and **no GitHub authentication was available**
   (no `gh` CLI, no `~/.ssh`, no `~/.git-credentials`, no `~/.netrc`, no `GITHUB_TOKEN`). Nothing
   has been published anywhere.

---

## 4. Environment setup on the local machine

```bash
# 1. Python environment (Python 3.11+ recommended; 3.13.18 was used here)
cd HelpDesk-Agent-AI
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e '.[phase1,phase2,phase4,test]'

# 2. Speech models (real weights, kept OUTSIDE the repository)
mkdir -p ~/.cache/helpdesk-models/whisper ~/.cache/helpdesk-models/piper
python - <<'PY'
from faster_whisper import WhisperModel
WhisperModel("base.en", device="cpu", compute_type="int8",
             download_root="$HOME/.cache/helpdesk-models/whisper")
PY
cd ~/.cache/helpdesk-models/piper
curl -sL -O https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx
curl -sL -O https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json

# 3. Real LLM (any one of these)
ollama serve &
ollama pull qwen2.5:3b          # much better prose than the 0.5b used in the sandbox
# or: export GROQ_API_KEY=... ; export LLM_PROVIDER=groq

# 4. Database + policy index
cp .env.example .env            # then edit the placeholders
make init-db
make ingest
```

Model sizes for planning: Whisper `base.en` ≈ 141 MB, Piper `en_US-lessac-medium` ≈ 63 MB,
MiniLM-L6-v2 ≈ 90 MB, Ollama `qwen2.5:3b` ≈ 1.9 GB.

---

## 5. Exact next steps

### Finish Phase 4

1. `make lint` and re-run every backend group from §2 to confirm the baseline on the new machine.
2. `pytest backend/tests/test_voice_phase4.py -q` — expect 31 passed; note this needs the two
   speech models present or the model-dependent tests will skip (`requires_voice_models`).
3. Re-run the genuine end-to-end voice evidence (replace `--model` if you pulled a bigger model):
   ```bash
   PYTHONPATH=backend python -m scripts.voice_demo --model qwen2.5:3b
   ```
   Expect 6 exchanges: legitimate policy question, spoken injection, unauthorized E105 query,
   spoken "yes" without a pending ticket (must not confirm), ticket creation by voice, spoken
   confirmation. Audio, transcripts and JSON land in `docs/voice/`. Delete the stale partial files
   first so the evidence set is from one clean run.
4. Confirm the spoken injection is refused, the E105 query is denied with
   *"Not authorized to access that employee's records."*, and that a spoken "yes" cannot confirm a
   ticket the session never created.
5. Add voice configuration to `.env.example`; add `python-multipart` and an `av` bound to the
   `phase4` extra; add the model download step to the `Dockerfile`/Compose docs; extend
   `docs/REQUIREMENTS_TRACEABILITY.md` (MR6/MR7) and `README.md`.
6. Write `docs/PHASE4_REPORT.md` quoting only results you actually observed.

### Phase 5 — frontend (not started)

React + TypeScript + Vite app in `frontend/` against the existing API:
`/api/health`, `/api/ready`, `/api/demo/session`, `/api/chat`, `/api/citations/{session_id}`,
`/api/voice/status`, `/api/voice/chat`, `/api/voice/speak`, `/api/voice/audio/{id}`.
Required: text chat, `MediaRecorder` microphone capture with start/stop, audio upload fallback,
transcript display, spoken reply playback, expandable citations, suggested questions, ticket
preview + explicit confirmation, reset, loading/recording/error states, connectivity indicator,
accessible responsive layout. Never expose provider keys, never trust a client-supplied employee
identity, never render model output as raw HTML. Add Vitest component tests, `tsc --noEmit`,
`vite build`, a Compose service, and `docs/PHASE5_REPORT.md`.

### Phase 6 — validation (not started)

Re-run every suite, the canonical 12-question run (`make sample-qa`), the voice demo, ruff,
a secret scan, and the frontend checks. Improve answer clarity/grounding with the larger model
without weakening citation validation. Verify Docker and Python 3.11 locally, or document them as
unverified. Write `docs/PHASE6_REPORT.md`.

### Phase 7 — submission preparation (not started)

Finalize `README.md` (architecture diagram, stack, RAG/MCP/security/voice sections, actual sample
answers, actual test results, limitations), CI workflow, `.env.example`, `.gitignore`, traceability,
`docs/LOOM_DEMO_SCRIPT.md` (<5 min), `docs/SUBMISSION.md`, `docs/FINAL_REPORT.md`, and a clean
source-only archive. Publish to `karthikreddy06/HelpDesk-Agent-AI` only with real credentials.

---

## 6. Security posture (unchanged by migration)

- No secrets in the repository: `.env` is absent and git-ignored; `.env.example` contains
  placeholders only. A pattern scan over 95 source files found no live credentials — only
  deliberate redaction-test fixtures in `test_security.py` / `test_security_phase3.py`
  (`uri-secret`, `sk-abcdef…`, `ghp_abcdef…`, AWS's documented example key) and f-string
  interpolations of runtime-generated passwords in `conftest.py`, `sample_qa.py`, `voice_demo.py`.
- All people, policies and tickets remain synthetic. The demo employee selector is not
  authentication; `APP_ENV=production` still fails closed in the MCP server.
- Injection and PII screening remain heuristic defense in depth, not a guarantee.
