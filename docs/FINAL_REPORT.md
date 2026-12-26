# Final assignment report — 2026-12-26

HelpDesk-Agent-AI is a local HR/IT helpdesk demo for fictional Northwind Labs. The React UI calls FastAPI; a compiled LangGraph validates and classifies requests, retrieves policy evidence from MiniLM/Qdrant or calls scoped FastMCP tools backed by PostgreSQL, then answers through local Ollama. Whisper transcription feeds the same guarded ChatService as typed input, and Piper speaks a shorter excerpt of the complete cited answer. Ticket writes require a server-held preview and explicit confirmation.

## Assignment compliance

| Requirement | Status | Evidence and boundary |
|---|---|---|
| LangGraph agentic framework | **Verified locally** | Compiled graph with conditional routes, tool/retrieval nodes, refusal, citation checks and redaction; backend suite. |
| Vector database RAG and grounded citations | **Verified locally** | 12 fictional policies, 60 MiniLM/Qdrant chunks; actual canonical answers and voice evidence cite validated document sections. |
| Genuine MCP and PostgreSQL | **Verified locally** | FastMCP stdio and scoped, parameterized PostgreSQL tools; E102 data and ticket operations exercised. |
| Employee-specific authorization | **Verified locally** | Server-bound E102 demo identity; E105 access denied at MCP boundary. Demo selection is not production authentication. |
| Injection defense, PII redaction, domain refusal | **Verified baseline** | Direct and indirect payloads, encoded/obfuscated variants, PII redaction, out-of-domain and unanswerable refusals covered by tests and canonical questions. Filters remain heuristic. |
| At least ten real sample Q&As | **Verified locally** | 12/12 expected outcomes with actual answers in [SAMPLE_QA_PHASE6.md](SAMPLE_QA_PHASE6.md) and README. Includes two injections and an unanswerable question. |
| Two-way voice and shared guardrails | **Verified locally** | Six genuine synthetic-audio exchanges, real Whisper/agent/Piper, plus a user-reported successful physical Chrome microphone exchange. No manual audio file was supplied. |
| Ticket creation bonus | **Verified locally** | Real MCP tool, preview with no write, explicit confirmation, ownership check and idempotent retry. |
| Docker Compose and `.env.example` | **Partially verified** | Compose configuration parsed; Docker engine unavailable for build and runtime checks. |
| GitHub repository | **Partially verified for submission** | Private `main` is published as a backup in Phase 7. Reviewer access or an approved visibility change is still required for a public-link submission. |
| Loom demonstration | **Pending manual action** | [LOOM_DEMO_SCRIPT.md](LOOM_DEMO_SCRIPT.md) prepared for a live recording under 4:45; no Loom URL exists yet. |
| Short submission write-up | **Prepared** | [SUBMISSION.md](SUBMISSION.md) includes the repository and an explicit Loom placeholder. |

## Validation evidence

- The complete backend suite before the last narrow voice tuning: **170 passed, 1 skipped**. The opt-in real Ollama inference test passed separately (**1 passed, 3 deselected**). These are distinct runs; no overlapping counts are summed.
- The canonical integration run: **12/12 expected outcomes**, with genuine PostgreSQL, MCP, Qdrant, LangGraph and Ollama. The run preceded later narrow fixes; affected security/API/voice regressions were rerun.
- After the voice optimization: **36/36** targeted voice tests and Ruff passed. The full backend suite was not rerun against that latest change.
- Frontend: **10/10** component tests, TypeScript typecheck, ESLint, and Vite production build passed in Phase 6. `npm audit` reported **zero** production or development advisories.
- Phase 5 and 6 live browser checks covered desktop/mobile layout, citations, real voice upload and playback, ticket preview/confirmation, reset and error recovery. The user subsequently completed the physical microphone check in Chrome: Whisper heard “North Wing Labs,” the agent answered the intended annual-leave question with three citations, and Piper playback worked.
- The focused [VOICE_PERFORMANCE_REPORT.md](VOICE_PERFORMANCE_REPORT.md) records cold/warm per-stage timings. Warm totals of **39.1 s** before and **12.3 s** after were observed, but LLM output variation prevents a sustained speedup claim. The directly targeted STT and TTS stages improved from **3.4 → 2.6 s** and **4.6 → 2.5 s** in those runs.

## Security and limitations

The agent screens direct and retrieved-content injections, validates policy metadata/citations, redacts PII and secrets, refuses unsupported requests, and exposes only allowlisted traces/errors. MCP validates tool plans, binds demo identity server-side, enforces cross-employee authorization, uses parameterized SQL and least-privilege roles. Reply audio is bounded, expires, and checks session ownership. Uploads have size/duration/format validation; the frontend renders Markdown without raw HTML. Ticket confirmation and idempotency are enforced server-side. A Phase 6 fix disables demo-session creation in production mode until trusted authentication exists.

These protections do not constitute production authentication or a guarantee against all injection/PII attacks. Run the demo on localhost with synthetic data. The Docker engine was unavailable, so Compose runtime and image startup remain unverified. Real Groq inference, Edge TTS, and usable RTX 2050 acceleration are also unverified. A separate Ollama GPU probe timed out and Faster Whisper CUDA inference lacked `cublas64_12.dll`; CPU Ollama and CPU `int8` Whisper remain the working configuration. GitHub Actions must be read from the current remote run state; a pending or failing workflow is not a passing result.

The Phase 7 scan covered **167 tracked files and 272 historical Git objects**. No tracked or historical filename matched environment-file, model-weight, virtual-environment, dependency-installation, runtime-database, cache, or build-artifact patterns; no file exceeded 10 MB. The only secret-pattern match was a deliberately synthetic redaction-test fixture in `backend/tests/test_security_phase3.py`. No real credential was identified. A pattern scan cannot prove the absence of every possible secret format.

## Remaining manual submission steps

1. Record the **live** Loom demo using [LOOM_DEMO_SCRIPT.md](LOOM_DEMO_SCRIPT.md), then add its real URL to [SUBMISSION.md](SUBMISSION.md).
2. Keep the repository private until its owner approves public visibility. Before submitting, either grant the reviewer access or explicitly approve making it public; the original assignment asks for a public repository.
3. Review the Wellfound response and links, then submit it manually. No application submission is performed by this project workflow.
4. If Docker runtime proof is required, start Docker Desktop and run the exact commands in [PHASE6_REPORT.md](PHASE6_REPORT.md). Resolve any resulting failures before claiming Compose runtime success.

The native Windows demo URL is `http://127.0.0.1:5173`; the API health and readiness endpoints are on port 8000. The [README](../README.md) contains setup, actual sample answers, screenshots, architecture and API instructions. This repository carries an MIT license for its own source code; third-party models and dependencies retain their own terms.
# 26 December enterprise upgrade addendum

GitHub visibility is public. The owner directed that this upgrade not be pushed, so the new
commit and source ZIP remain local pending a separate publication decision.

Release verification update: the owner subsequently authorized a push if final checks pass.
The final backend suite passed 177 with 1 skipped. Authenticated warm voice took 2.411 s with
Groq, three citations and Piper audio. See `VOICE_RELEASE_PROFILE.md` for stage measurements
and the qualified explanation of the earlier 51.88 s observation.

The local application now supports employee login, PostgreSQL sessions and conversation history,
employee profile, and owner-scoped ticket dashboard. See `ENTERPRISE_UPGRADE_REPORT.md` for
current evidence, `AUTHENTICATED_QA.md` for 10 actual authenticated answers and provider
metadata, and `SECURITY_DESIGN.md` for the auth boundary. The prior Phase 7 evidence below
predates this upgrade and remains historical. A physical microphone test was reported earlier;
the upgraded audio fixture passed Whisper → agent → Piper with HTTP 200 and playable audio.
