# Enterprise upgrade checkpoint — 26 December 2026

## Scope and architecture

The existing RAG, LangGraph, FastMCP, PostgreSQL, Whisper, Piper, Groq primary, and Ollama
fallback remain in place. The application now uses `AUTH_MODE=employee` locally. FastAPI verifies
an Argon2id password against the synthetic employee table and issues an opaque, eight-hour
HttpOnly cookie. Only the token hash is stored in PostgreSQL. Mutations require a session-bound
CSRF header. The backend derives employee identity from that session; the browser cannot set it.
Each stdio MCP subprocess receives the resolved identity in a restricted process environment,
and the existing MCP tool checks still resolve the role and owner from PostgreSQL.

The additive `enterprise.sql` migration introduces credentials, sessions, conversations, and
messages. Conversations and citations are owner scoped. Only redacted visible exchanges are
stored; recordings and internal traces are not. Ticket listing/detail use the authenticated
employee owner. Ticket creation still occurs only through the existing agent confirmation flow.
The frontend includes login, refresh restoration, history, rename/delete, My Profile, My Tickets,
and the existing text and voice controls.

## Reproduction

1. Start the documented local PostgreSQL, Ollama, and Vite services. Keep `.env` private.
2. Set `AUTH_MODE=employee`, `MCP_TRANSPORT=stdio`, and the existing Groq/Ollama settings in `.env`.
3. Run `SEED=false` with `backend/scripts/init_db.py` using the existing admin DSN and role
   password environment variables. This adds tables and privileges without resetting tickets.
4. In **development only**, run `backend/scripts/provision_demo_accounts.py`. The public synthetic
   login values are in the README. In production, demo credentials are refused.
5. Run `PYTHONPATH=backend .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
   (set `PYTHONPATH` in PowerShell separately), then `npm run dev` from `frontend`.
6. Open <http://127.0.0.1:5173> and sign in. `GET /api/health` and `/api/ready` are public;
   employee, conversation, citation, ticket, and voice data routes require a session.

## Observed verification

- Additive local migration: succeeded with `SEED=false`; no destructive reset.
- Three synthetic accounts provisioned in development.
- Real database login E102: 200; profile: 200; conversation create/read: 200; tickets: 200;
  logout: 200; `/auth/me` after logout: 401.
- Real MCP stdio discovery in employee mode: five tools.
- Live health and readiness: 200/200; Vite frontend: 200.
- Consolidated backend suite after the answer guard: 175 passed, 1 failed, 1 skipped. The lone
  failure was an older test double without `auth_mode`; the focused rerun passed after a
  compatibility fix. This is 176 distinct backend tests passing across the run and rerun,
  with one skipped; it is not a claim of a fresh green full-suite run after that fix.
- Frontend tests: 12 passed. TypeScript production build and ESLint passed. Ruff and
  `docker compose config --quiet` passed. Docker Engine was unavailable for runtime checks.
- Browser: E102 login and personalized workspace/history visibly verified in the local browser.
- Real authenticated policy answer: HTTP 200, `completed`, three citations, persisted exchange.
  A cold/recovery request took 59.52 seconds; a fresh 10-question run is in
  [AUTHENTICATED_QA.md](AUTHENTICATED_QA.md). Its first policy answer took 23.61 seconds,
  and its warm work-from-home Groq answer took 1.24 seconds. The provider varied by answer;
  the transcript records actual trace metadata.
- Initial unanswerable #9 returned an irrelevant citation. The affected rerun returned
  `refused` with zero citations after the guard fix (70.62 seconds).
- Ticket preview: HTTP 200, `awaiting_confirmation`, zero new tickets. Explicit confirmation:
  HTTP 200, `completed`, exactly one new owner-scoped ticket. The new ticket appeared in the
  browser My Tickets page.
- Real audio fixture through Whisper, shared agent and Piper: HTTP 200, completed answer,
  four citations, transcript present, audio URL present, Piper selected; playback fetch HTTP
  200, 688,684 WAV bytes. Total request time 51.88 seconds. LLM provider for that individual
  voice exchange was not captured, so no Groq claim is made for it.
- Browser: E102 profile and ticket list appeared; logout returned to login; E105 login showed
  no E102 conversation history or tickets. E105 services and voice readiness indicators became
  ready. A physical microphone run on the upgraded UI remains for the user's recording.

## Limitations

Docker Engine was unavailable for container runtime testing. The local PostgreSQL cluster has
WIN1252 server encoding; the conversation store encodes visible message text as ASCII-safe JSON
to preserve Unicode. Conversation titles can replace unsupported characters. A new deployment
should use a UTF-8 database. Argon2id credential provisioning is synthetic and local; no SSO,
recovery flow, or external identity provider is included. Login rate limiting is per API process,
so a scaled production deployment needs a shared limiter. Conversations persist visible history
but are not fed back to the agent as privileged context. Production rollout needs HTTPS, real
credential provisioning, network hardening, and independent security review.

## Final release verification addendum

After the focused voice investigation, the complete backend suite passed **177 tests, 1 skipped**
in 82.69 s. A real warm authenticated HTTP voice request took **2.411 s**, returned Groq
provider metadata, three citations and Piper audio. The detailed cold and warm stage profile is
in [VOICE_RELEASE_PROFILE.md](VOICE_RELEASE_PROFILE.md). No provider configuration change was
needed. The older 51.88 s voice exchange remains a valid observation with an unknown individual
provider; backend logs show two Groq failure events without request timestamps.

The final Git scan found no tracked `.env`, model weights, virtual environment, runtime database,
or current local secret values in tracked files/history. One token-shaped history hit is a
synthetic `SECRET_SAMPLES` literal in a security regression test, not a configured credential.
The production synthetic-password refusal test passed. README contains 10 fresh authenticated
evaluated questions, including two injection attempts and an unanswerable question with its
corrected refusal evidence. Docker runtime and physical microphone verification of this
upgraded build remain unverified.
At the previous publishing checkpoint, GitHub reported the repository as public and the owner
paused the push. The owner subsequently authorized release to the same public repository after
the final security and regression gates. No visibility change is part of this release.
