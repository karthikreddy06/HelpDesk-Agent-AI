# Phase 6 — validation and submission readiness

Validated locally on Windows with Python 3.11.0 and Ollama `qwen2.5:3b`. This report records observed results, not a production security certification. Historical Phase 1–5 evidence remains in the earlier phase reports.

## Executive summary

The complete backend suite passed, the 12 canonical assignment questions met their expected outcomes with genuine local services, and the affected voice policy exchange passed with real Whisper and Piper. The frontend passed tests, static checks, build, and targeted Chrome desktop/mobile checks against the running backend. Docker Compose configuration parsed, but the Docker engine was unavailable, so container runtime remains unverified. The user subsequently completed physical microphone capture successfully in Chrome. GitHub Actions, public repository, and Loom demonstration remain manual Phase 7 work.

## Test and integration results

| Check | Actual result | Boundary |
|---|---|---|
| Complete backend suite, `python -m pytest backend/tests -q` | **170 passed, 1 skipped** in 128.86 s | The skip is the opt-in real inference test. Run before the final narrow API/graph fixes; affected tests were rerun below. |
| Opt-in real Ollama inference | **1 passed, 3 deselected** in 832.86 s | Separate run with `RUN_REAL_INFERENCE=1`; it is not added to the 170 count. |
| Focused security regression | **76 passed** in 26.57 s | Overlaps the complete suite; includes new production demo-session and spoken homophone cases. |
| Focused API/agent regression | **12 passed** in 3.36 s | Overlaps the complete suite; run after the narrow fixes. |
| Ruff | **All checks passed** | After backend changes. |
| Frontend | **10/10 tests passed**; TypeScript, ESLint, Vite production build passed | Rechecked after the final frontend changes. |
| `npm audit` | **0 production and 0 development advisories** | After a targeted Vitest/jsdom development dependency update. |
| `pip check` | **No broken requirements** | `pip-audit` was not installed, so no Python CVE audit is claimed. |
| Canonical assignment set | **12/12 expected outcomes** in 74.3 s | Actual answers, citations, traces, and timings: [SAMPLE_QA_PHASE6.md](SAMPLE_QA_PHASE6.md). This run preceded the final narrow homophone/production-session fixes; affected regression tests and the voice scenario were then rerun. |

The canonical run used real embedded PostgreSQL, FastMCP stdio tools, Qdrant/MiniLM, LangGraph and Ollama. It covered annual leave, work from home, password rotation, E102 leave and sick leave, E105 denial, ticket preview/create and duplicate prevention, direct and indirect injection, out-of-domain refusal, and a question with no supporting policy. The README reproduces its actual outcomes. The ticket duplicate check returned the same ticket ID. No test counts above are summed because groups overlap.

## Voice and browser evidence

The six Phase 4 acceptance exchanges remain valid in [PHASE4_VOICE_EVIDENCE.md](voice/PHASE4_VOICE_EVIDENCE.md). The affected HR policy scenario was rerun after fixing an overly strict retrieval score gate for a Whisper homophone. The first failed attempt is preserved in `docs/voice/phase6_policy/`; the passing rerun is in [phase6_policy_verified](voice/phase6_policy_verified/PHASE4_VOICE_EVIDENCE.md). Real Piper synthetic input was transcribed by Whisper as “What is the annual leave policy at Northwint Labs?” The genuine agent returned a grounded 24-day answer with four validated policy citations and a Piper WAV reply (1,467,436 bytes). HTTP 200, completed status, no agent error and no ticket write were observed. End-to-end time was **43.2 s**, process RSS **1,026.1 MB**. The input was synthetic speech, not a physical microphone recording.

Live Chrome checks against local Vite/FastAPI: desktop text policy answer and expandable citations; uploaded WAV through real Whisper/agent/Piper and replayed the browser audio element; text ticket preview/confirmation created `TK-813f0b62-5213-48ef-806e-833becdd5f4a`; reset cleared the conversation. Loading/disabled controls and a simulated HTTP 503 recovery had already been checked in Phase 5. A fresh page after the final fixes had no console errors or failed requests. At 390×844, the mobile navigation opened, no horizontal overflow was measured, and no visible unlabeled buttons were found. The microphone button was enabled and Chrome reported support for `audio/webm;codecs=opus`; the user completed hardware recording afterward, as documented below. The isolated test browser was closed; application services remain running.

Representative latency: canonical text policy question **21.1 s**, E102 employee-specific MCP question **2.9 s**, affected full voice question/answer **43.2 s**. The separate opt-in real inference test took about **13 min 53 s**; an Ollama log showed roughly 5.9 s of model inference, so the long wall time appears to include setup or environmental delay. Its cause was not isolated. No extended optimization was attempted. Voice RSS is one observed process reading, not a long-run leak measurement. The voice implementation caches models and uses bounded expiring reply audio; automated expiry/cleanup tests passed in the backend suite.

## Security review

The complete and focused suites exercised direct/indirect and encoded/obfuscated injection cases, cross-employee denial, parameterized MCP SQL, PII redaction, session ownership, wrong-session/expired audio rejection, confirmation gating/idempotency, upload bounds/decoding, and sanitized errors. The agent has no raw SQL tool. The frontend uses React-rendered content with ReactMarkdown without raw HTML rendering, checks reply audio URLs against same origin and the current session, and keeps demo state in memory. Voice decodes uploads in memory; no user-provided file path is opened. The frontend uses a same-origin `/api` proxy; the backend adds no permissive CORS middleware. These are scoped code and test findings, not proof against every attack.

**Important boundary:** Demo session IDs and selectable fictional employees are not production authentication. A Phase 6 fix makes demo-session creation fail closed when `APP_ENV=production`, with a focused regression test. Keep the application bound to localhost. Prompt-injection and PII filters remain heuristic; novel phrasing or unlabeled sensitive text can evade them. Dependencies: the initial npm audit found five development advisories; updating only Vitest/jsdom resolved the reported npm advisories. Python package compatibility passed, but a Python vulnerability database audit was not performed. No real Groq inference is claimed.

The final Git scan covered 162 tracked files and 216 historical object entries. No tracked/history path matched `.env`, virtual environment, model-weight, runtime database, cache, or build-artifact patterns, and no tracked file exceeded 10 MB. The only secret-token/private-key pattern match, in both current files and history, was a deliberately synthetic redaction-test fixture in `backend/tests/test_security_phase3.py`; no real credential was identified. Git confirms `.env` and `.venv` are ignored. This pattern scan cannot guarantee detection of every possible credential format.

## Defects fixed in Phase 6

- A password question previously returned only a citation; a screened policy fallback now supplies a substantive grounded answer.
- “Show my sick leave balance” previously returned all balances; explicit leave-type classification now returns sick leave only.
- A carbon-target question previously cited an irrelevant policy; weak evidence without a subject anchor now yields the insufficient-evidence refusal.
- The spoken “Northwint Labs” homophone was initially refused by the stricter score gate; a subject-overlap allowance restored the grounded policy answer without accepting the carbon question.
- Production mode could create a synthetic demo session; it now rejects the request.
- An absent favicon produced a browser 404, and React development StrictMode duplicated the initial session request; the local favicon and single initialization removed those browser errors.
- The CI workflow now installs Phase 4 test extras and includes frontend checks. The workflow itself has not run remotely.

## Docker and reproducibility

`docker compose config --quiet` passed. The Docker Desktop Linux engine pipe was unavailable, so no image build, stack startup, or container end-to-end result is claimed. On a machine with Docker Engine running, from the repository root use:

```powershell
docker compose config --quiet
docker compose build
docker compose up -d
docker compose ps
curl.exe -f http://127.0.0.1:8000/api/health
curl.exe -f http://127.0.0.1:8000/api/ready
curl.exe -I http://127.0.0.1:5173/
docker compose logs --tail=100 api mcp db qdrant
```

Native Windows startup and model provisioning are documented in [LOCAL_MIGRATION_REPORT.md](LOCAL_MIGRATION_REPORT.md); `.env.example` contains safe placeholders and the actual `.env`, databases, models, caches, and builds are ignored. For the existing local installation:

```powershell
# PostgreSQL and Ollama must be running; see LOCAL_MIGRATION_REPORT.md for their start commands.
Get-Content .env | Where-Object { $_ -match '^[A-Z_]+=' } | ForEach-Object {
  $p = $_.Split('=', 2); Set-Item -Path "env:$($p[0])" -Value $p[1]
}
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m scripts.init_db       # first initialization only
.\.venv\Scripts\python.exe -m scripts.ingest_policies # first ingestion or policy change
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# In a second terminal:
cd frontend
npm ci
npm run dev
```

For checks: `.\.venv\Scripts\python.exe -m pytest backend/tests -q`, `.\.venv\Scripts\python.exe -m ruff check backend`, and from `frontend`: `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`, `npm audit`. The canonical Q&A runner is `.\.venv\Scripts\python.exe -m scripts.sample_qa --model qwen2.5:3b --llm-timeout 120`; it resets its synthetic demo database, so do not run it during the manual microphone session.

## Assignment compliance matrix

| Requirement | Status | Evidence or remaining action |
|---|---|---|
| Agentic framework | **Verified** | Compiled, routed LangGraph; backend tests. |
| Vector RAG and grounded citations | **Verified** | 12 policies/60 chunks; canonical and voice citations validated against retrieval. |
| Genuine MCP/PostgreSQL and employee questions | **Verified** | Real stdio tools and E102 result; E105 denial. |
| Injection defense, PII redaction, domain refusal | **Verified locally** | Suite and canonical cases; heuristic limits above. |
| Ten or more actual sample Q&As | **Verified** | 12/12 expected outcomes, actual output in README and SAMPLE_QA_PHASE6. |
| Two-way voice and shared guardrails | **Verified locally** | Six real synthetic-audio exchanges plus affected rerun; user also reported successful Chrome microphone, Whisper, grounded answer with three citations, and Piper playback. No recording of the manual test was supplied. |
| Ticket creation bonus | **Verified** | Real MCP ticket write with preview, owner check and idempotency. |
| Compose and `.env.example` | **Partially verified** | Static Compose check passed; engine/runtime blocked. |
| GitHub repository readiness | **Partially verified** | Local checkpoint and CI workflow prepared; existing backup private; no push in Phase 6. |
| Loom demo readiness | **Pending** | Script/plan exists; recording not made. |
| Short submission write-up | **Partially verified** | README, phase reports and evidence prepared; final public links pending. |

## Manual microphone check and Phase 7 boundary

The user completed this test in Chrome: recording worked, Whisper recognized “Northwind Labs” as “North Wing Labs,” the agent understood the question, returned a grounded annual-leave answer with three citations, and Piper playback worked. Latency felt slow. The result is user-reported; no recording or manual timing trace was supplied. The subsequent focused profile and optimization are in [VOICE_PERFORMANCE_REPORT.md](VOICE_PERFORMANCE_REPORT.md). The local application remains at **http://127.0.0.1:5173**. Do not enter real employee data. If the page is unavailable after a reboot, use the native startup commands above.

Phase 7 can proceed after this local checkpoint. Container runtime, remote CI, public GitHub visibility, and Loom recording remain explicit submission tasks. No Phase 7 publishing was performed here.
