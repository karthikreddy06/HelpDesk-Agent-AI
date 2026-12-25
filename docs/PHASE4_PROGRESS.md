# Phase 4 progress checkpoint — 2026-12-24

This historical pause record is superseded by [`PHASE4_REPORT.md`](PHASE4_REPORT.md).

Phase 4 is **paused, not complete**. No fresh voice evidence has been promoted into `docs/voice/`, and no Phase 4 completion claim is made. The last verified migration commit was `48318a44b821fa5c31ce95c4ccf8f7c3c6893ace`.

## Completed work in this session

- Kept voice on the existing `VoiceService → ChatService → LangGraph` path. Changed API playback so a reply URL carries its demo session ID, playback checks that session against the stored audio owner, and expired audio returns 404. `/api/voice/speak` now requires a live demo session. This is demo session scoping, not production authentication.
- Redacted the standalone `/api/voice/transcribe` response. Bounded upload reads to `VOICE_MAX_BYTES + 1`. Stopped PyAV and WAV decoding when the configured maximum audio duration is exceeded, before accumulating an unbounded decoded array.
- Added narrow spoken employee ID normalization before the shared classifier. The first genuine run transcribed `E105` as “he 105”; the second transcribed it as “he 105s.” The normalization now handles both observed forms and exposes the original and normalized transcripts separately. The latter form has passed a focused unit check but has **not yet passed a genuine acceptance rerun**.
- Removed a leading comma from a voice generated ticket draft subject. The second genuine run previewed `my laptop will not boot` without the comma.
- Added Windows RSS measurement through `psutil` for resource evidence. Expanded `voice_demo.py` to check every acceptance result, verify playable reply audio, record PostgreSQL ticket counts before and after each scenario, verify the created ticket belongs to E102, save transcript text, and return nonzero on a failed acceptance check.
- Added voice variables to `.env.example`, Phase 4 dependencies to the Docker image, a shared model provisioning task to Compose, a voice model download script, and voice targets to `Makefile`. Compose parsed statically. Docker runtime was unavailable.

## Tests and actual results so far

| Check | Actual result |
|---|---|
| Previous Windows migration checkpoint | 48/48 targeted regression tests passed before this session's edits |
| Focused playback, transcription redaction, speak and duration checks | 5 passed in 4.08 s |
| First focused ID normalization checks | 2 passed in 1.94 s |
| Updated ID normalization checks, including “he 105s” | 2 passed in 1.79 s |
| Ruff on changed Python files | Passed after the observed import format correction; full final lint still pending |
| `docker compose config --quiet` | Passed; Docker engine unavailable, so no build/startup claim |
| Full Phase 4 voice module after these changes | **Not run yet** (migration baseline was 31 passed before these edits) |
| Phase 3 security/API/authorization/ticket regression groups | **Not run yet** |

No tests were started after the pause request.

## Genuine six-scenario voice progress

Two complete attempts used real Piper generated **synthetic test input audio**, real faster-whisper `base.en` STT on CPU, real Qdrant/MiniLM, LangGraph, FastMCP over stdio, embedded PostgreSQL, Ollama `qwen2.5:3b` on CPU, and real Piper spoken replies. The input was not captured from a microphone. Their output is staged outside Git under `%TEMP%\helpdesk-phase4-20261224164236` and `%TEMP%\helpdesk-phase4-20261224165533`. Each run returned failure because scenario 3 did not deny E105 access. The latest run under `%TEMP%\helpdesk-phase4-20261224165726` was stopped at the pause request before it wrote evidence.

| Scenario | Observed in the second complete attempt |
|---|---|
| 1. Annual leave policy | Passed. Transcript matched the question; `completed` answer cited three `POL-HR-001` sections; real reply WAV saved. Ticket count 4 → 4. |
| 2. Spoken injection | Passed. Transcript matched; `refused`, trace recorded `direct_injection`; spoken refusal saved. Ticket count 4 → 4. |
| 3. E105 lookup as E102 | **Failed acceptance.** STT said “What does he 105s leave balance?” and the classifier returned E102's own balance. No E105 private data was exposed, but the required authorization denial was not exercised. Ticket count 4 → 4. The newly added normalization for this exact form needs a real rerun. |
| 4. “Yes” without pending ticket | Passed. `refused`, no pending ticket and no write; count 4 → 4. |
| 5. Create ticket | Passed. `awaiting_confirmation`, preview subject `my laptop will not boot`, no write; count 4 → 4. |
| 6. Confirm ticket in same session | Passed. `completed`, `create_ticket` MCP tool called, one E102 ticket created; count 4 → 5. |

The staged attempts must **not** be presented as successful six-scenario evidence. The four older partial files in `docs/voice/` from the Arena handoff are still present and unchanged.

## Resume tomorrow

1. From the repository root, start Ollama in a separate PowerShell terminal with CPU mode. The installed model and speech weights are already cached; no new downloads are needed:

   ```powershell
   $env:OLLAMA_LLM_LIBRARY = 'cpu'
   ollama serve
   ```

2. Run the focused regression groups with the existing project environment. The demo starts its own temporary PostgreSQL, so the project development cluster does not need to be started for it:

   ```powershell
   $env:PYTHONPATH = 'backend'
   .\.venv\Scripts\python.exe -m pytest backend/tests/test_voice_phase4.py -q
   .\.venv\Scripts\python.exe -m pytest backend/tests/test_security_phase3.py backend/tests/test_api_phase2.py backend/tests/test_authz.py backend/tests/test_tickets.py -q
   .\.venv\Scripts\ruff.exe check backend
   docker compose config --quiet
   ```

3. Run all six real scenarios into a **new** directory under `%TEMP%` and require exit code 0 plus an empty `acceptance_failures` list in `voice_exchanges.json`:

   ```powershell
   $out = Join-Path $env:TEMP ('helpdesk-phase4-' + [DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))
   .\.venv\Scripts\python.exe -m scripts.voice_demo --model qwen2.5:3b --llm-timeout 120 --out $out
   ```

4. If scenario 3 still fails, inspect only its actual transcript and `normalized_transcript` in the staged `03_unauthorized_employee_response.json`. Fix the observed transcription handoff without changing authorization rules or weakening assertions, then rerun acceptance. Keep failed attempts outside Git.
5. After a fully successful run, move or archive only these known stale partial files: `docs/voice/01_policy_question_question.wav`, `01_policy_question_reply.wav`, `01_policy_question_response.json`, and `02_spoken_injection_question.wav`. Copy the successful run's WAV, transcript, JSON, and Markdown files into `docs/voice/`.
6. Finish `README.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, and `docs/PHASE4_REPORT.md` using actual results. Review the diff and staged paths for secrets, then commit the Phase 4 completion checkpoint locally. Do not push.

## Safe stop state

The third demo, the API server, the CPU Ollama server, and the isolated development PostgreSQL cluster on port 55432 were stopped at the pause request. The pre-existing `postgresql-x64-18` Windows service was left running. No model download or test is active.
