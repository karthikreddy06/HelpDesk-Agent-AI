# Continuing Development on Windows (Codex)

This project was built and verified in a Linux sandbox (Python 3.13.18). Everything below was
checked against the actual source in this archive, not assumed. It is written so a Codex session
on a Windows machine can resume from the current state without re-deriving the setup.

Read `docs/MIGRATION_HANDOFF.md` first — it records exactly which phases are finished, which are
not, and the next steps. This file only covers **Windows-specific setup**.

---

## 1. What the archive contains

```text
HelpDesk-Agent-AI/
├── backend/            app/ (agent, api, config, db, logging, mcp, rag, security, voice),
│                       scripts/ (init_db, ingest_policies, sample_qa, voice_demo),
│                       tests/ (15 modules + conftest.py)
├── data/policies/      12 synthetic HR/IT policies (60 chunks)
├── docs/               architecture, security design, phase reports, voice evidence, this file
├── Dockerfile, docker-compose.yml, Makefile, pyproject.toml, README.md
├── .env.example, .gitignore, .dockerignore, .github/workflows/ci.yml
```

Not included, by design: `.env`, virtual environments, model weights, caches, runtime databases,
`node_modules`, build output. There are no credentials anywhere in the archive.

## 2. Prerequisites

| Requirement | Notes |
|---|---|
| Python **3.11+** | CI targets 3.11; development here used 3.13.18. Both are expected to work. |
| Git for Windows | Only for your own version control. |
| ~4 GB free disk | Dependencies ≈ 1.5 GB, speech models ≈ 210 MB, MiniLM ≈ 90 MB, Ollama model ≈ 0.4–1.9 GB. |
| 8 GB RAM recommended | The original sandbox had only ~2 GB, which is what forced the migration. |

Docker Desktop is **optional**. `docker compose` works on Windows, but the backend and all tests
also run natively.

## 3. Native setup (PowerShell)

```powershell
cd HelpDesk-Agent-AI
py -3.11 -m venv .venv          # or: python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[phase1,phase2,phase4,test]"
```

If `Activate.ps1` is blocked: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

Note the quotes around `".[…]"` — PowerShell needs them; the `Makefile` uses single quotes.

## 4. Windows compatibility — verified against the source

These are the four places where Windows could have been a problem, and the actual state of each:

1. **`backend/app/voice/memory.py` calls `libc.so.6` / `malloc_trim`.**
   Guarded by `try/except` — on Windows it logs *"malloc_trim unavailable on this platform"* and
   `gc.collect()` alone is used. `resident_mb()` reads `/proc/self/status`, catches `OSError` and
   returns `None`. **No code change is required.** Memory pressure is also far less likely on a
   normal Windows machine than on the 2 GB sandbox.

2. **Test database.** `backend/conftest.py` uses `embedded-postgres==18.6.3`, which declares
   `Operating System :: Microsoft :: Windows`, ships its own PostgreSQL binaries in the wheel
   (`pginstall/bin`), strips `.exe` from command names, and guards `os.geteuid()` behind
   `platform.system() != 'Windows'`. **The database-backed tests are expected to run natively on
   Windows with no PostgreSQL installation.** This is the single most important compatibility
   fact for continuing development here.

3. **Paths.** All application code uses `pathlib.Path` and `Path.home()`; there are no hard-coded
   `/tmp`, `/home` or POSIX-only calls anywhere in `backend/app` or `backend/scripts`. Default model
   locations therefore resolve to `%USERPROFILE%\.cache\helpdesk-models\…`.

4. **`make` is not installed on Windows by default.** Every target is a one-liner — use the
   direct commands in §6 instead of the Makefile.

## 5. Speech models (needed for the 31 voice tests)

```powershell
mkdir "$env:USERPROFILE\.cache\helpdesk-models\whisper" -Force
mkdir "$env:USERPROFILE\.cache\helpdesk-models\piper"   -Force

python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8', download_root=r'$env:USERPROFILE\.cache\helpdesk-models\whisper')"

curl.exe -L -o "$env:USERPROFILE\.cache\helpdesk-models\piper\en_US-lessac-medium.onnx" `
  https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx
curl.exe -L -o "$env:USERPROFILE\.cache\helpdesk-models\piper\en_US-lessac-medium.onnx.json" `
  https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json
```

(`curl.exe` ships with Windows 10 1803+. Whisper `base.en` ≈ 141 MB, Piper voice ≈ 63 MB.)

With no models present the model-dependent voice tests **skip** rather than fail — the suite still
runs, it just proves less. `ffmpeg` is **not** required: `backend/app/voice/audio.py` decodes with
PyAV, which is installed as a wheel.

## 6. Commands (Makefile equivalents)

Set `PYTHONPATH` once per session — every script relies on it:

```powershell
$env:PYTHONPATH = "backend"

# lint  (make lint)
ruff check backend

# database  (make init-db) — needs a running PostgreSQL, e.g. Docker Desktop
docker compose up -d db
```

`init_db.py` reads `POSTGRES_SUPER_DSN`, `HELPDESK_APP_PASSWORD` and `HELPDESK_RO_PASSWORD` from
the **process environment**, not from pydantic settings. The Linux Makefile loads `.env` with
`set -a; . ./.env; set +a`, which has no PowerShell equivalent, so load it explicitly:

```powershell
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $k, $v = $_.Split('=', 2); Set-Item -Path "env:$($k.Trim())" -Value $v.Trim()
}
python -m scripts.init_db
```

Policy index — no configuration needed. `Settings` defaults already point inside the project
(`qdrant_path = <project>/qdrant_storage/policies`, `policy_dir = <project>/data/policies`) and
`Settings` reads `.env` itself:

```powershell
python -m scripts.ingest_policies
```

API — the entry point is `backend/app/main.py`, target `app.main:app` (confirmed in the Makefile):

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The Makefile's `install` target installs `.[phase1,phase2,test]` only. That is **not** enough for
the voice tests — use the §3 command, which adds `phase4`.

The Makefile's `test` target runs `pytest backend/tests -q` in a **single process**. Do not use it
on a constrained machine; use the separate groups in §7 instead.

## 7. Test execution order

Run groups **separately**, never as one monolithic process. This was necessary on the 2 GB sandbox
because combining the RAG and agent suites in one process exhausted memory
(`test_agent_phase2.py` + `test_rag_phase2.py` together once ran for 600 s and had to be killed).
On a larger machine this is less critical but is still the recommended order:

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests/test_security.py backend/tests/test_guardrails_phase2.py backend/tests/test_api_phase2.py backend/tests/test_llm_phase2.py backend/tests/test_agent_phase2.py -q   # 27 passed, 1 skipped
python -m pytest backend/tests/test_security_phase3.py -q                                                                                                                              # 71 passed
python -m pytest backend/tests/test_authz.py backend/tests/test_tickets.py backend/tests/test_db_init.py -q                                                                            # 19 passed
python -m pytest backend/tests/test_mcp_server.py backend/tests/test_agent_mcp_integration.py -q                                                                                           # 11 passed (Phase 3 result)
python -m pytest backend/tests/test_rag_phase2.py -q                                                                                                                                     # 3 passed (Phase 3 result)
python -m pytest backend/tests/test_mcp_sse.py -q                                                                                                                                         # 1 passed (Phase 3 result)
python -m pytest backend/tests/test_voice_phase4.py -q                                                                                                                                    # 31 passed (needs §5 models)
python -m pytest backend/tests -q -m real_inference                                                                                                                                       # opt-in, needs a live LLM
```

Counts in comments are the results actually observed in the Linux sandbox; treat them as the
expected baseline and re-verify. `ruff check backend` must report *All checks passed!*

## 8. Real LLM

```powershell
ollama serve                      # then, in another terminal
ollama pull qwen2.5:3b            # recommended: far better prose than the 0.5b used in the sandbox
```

Or use Groq — set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in `.env`. Groq was never exercised in
this project because no API key was available; do not describe it as verified until a real request
succeeds.

## 9. Environment file

```powershell
Copy-Item .env.example .env       # then edit the placeholders
Get-Content .env.example          # review every variable before setting values
```

Never commit `.env`. `.gitignore` already excludes it.

## 10. Docker Desktop (optional)

```powershell
docker compose config             # validate
docker compose up -d              # db, qdrant, init-db, ingest, mcp, ollama, api
docker compose logs -f api
```

Docker was **never run** in the original sandbox — no Docker daemon was available there. Treat the
Compose file as unverified until you have actually started it, and fix anything that surfaces.

## 11. Known gaps to be aware of before resuming

- Phase 4 end-to-end voice run is **incomplete**; `docs/voice/` holds partial evidence only.
- `docs/PHASE4_REPORT.md` does not exist yet.
- `.env.example`, `Dockerfile`, `docker-compose.yml`, `pyproject.toml` and `README.md` have **not**
  been updated for the voice settings/dependencies.
- `edge-tts` fallback is implemented but unverified (network service, disabled by default).
- Phases 5–7 (frontend, validation audit, submission preparation) have **not been started**;
  there is no `frontend/` directory.
- The React frontend described in the assignment must be created from scratch against the existing
  API — do not rebuild the backend, which is complete and verified.
