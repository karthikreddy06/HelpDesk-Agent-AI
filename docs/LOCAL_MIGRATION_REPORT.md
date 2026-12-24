# Local Windows migration checkpoint — 2026-12-24

## Machine and selected stack

| Item | Observed |
|---|---|
| OS | Windows 11 Home Single Language, build 26300, 64 bit |
| CPU | Intel Core i5-1240P, 12 cores / 16 logical processors |
| RAM | 15.71 GiB installed; 4.26 GiB free at initial inspection |
| GPU | NVIDIA GeForce RTX 2050, 4,096 MiB VRAM (3,833 MiB initially free); Intel Iris Xe also present |
| Disk | C: 98.3 GiB free initially; 95.8 GiB after setup |
| Python | 3.11.0 in `.venv` (also installed: 3.12 and 3.14) |
| Node / npm | 26.13.1 / 11.20.0 |
| Git | 2.53.0.windows.1 |
| Docker / Compose | 29.6.2 / v5.3.1; engine not running |
| PostgreSQL | Existing Windows service 18.6; separate project development cluster 18 on `127.0.0.1:55432` |
| Ollama | 0.40.25; selected installed `qwen2.5:3b` (1.9 GB) |
| FFmpeg | 9.0.2; application audio decoding uses PyAV |

Installed editable project extras: `phase1`, `phase2`, `phase4`, `test`. Key resolved packages include CPU PyTorch 2.16.0, Qdrant client 1.21.0, sentence-transformers 6.3.0, LangGraph 1.3.6, MCP 1.30.0, faster-whisper 1.2.1, Piper TTS 1.9.2, PyAV 18.1.1, and python-multipart 0.0.37. `pip check` found no broken requirements. No paid API is configured.

Models outside Git: existing Ollama `qwen2.5:3b` (also `llama3.2:1b`, `llama3.2:latest`, `nomic-embed-text:latest`), downloaded `sentence-transformers/all-MiniLM-L6-v2` in the user Hugging Face cache, downloaded Whisper `base.en` in `%USERPROFILE%\.cache\helpdesk-models\whisper`, and downloaded Piper `en_US-lessac-medium.onnx` plus its JSON metadata in `%USERPROFILE%\.cache\helpdesk-models\piper`. No duplicate Ollama model was pulled.

## Migration validation

Present: backend, six voice Python modules, 14 test modules, three SQL files, twelve policy Markdown files, project configuration, and handoff documentation. Active application paths use `pathlib`; the Linux `/proc` memory probe is guarded on Windows. Shell examples in some existing scripts/docs still use POSIX syntax, so the PowerShell commands below are the local reproduction path. The existing partial `docs/voice/` evidence remains partial; Phase 4 has not been completed.

| Check | Observed result |
|---|---|
| PostgreSQL development cluster and schema | `pg_isready`: accepting connections; `scripts.init_db`: `Database initialized (seed=True).` |
| Imports / dependency compatibility | FastAPI, MCP, Qdrant, LangGraph, Ollama adapter, faster-whisper, Piper, PyAV, torch imports succeeded; `pip check` clean; torch reports `CUDA available False` |
| Ruff | `All checks passed!` |
| Genuine database + MCP tests | `test_db_init.py` + `test_mcp_server.py`: **14 passed in 28.23 s** |
| Qdrant + MiniLM | Ingestion: **12 documents, 60 chunks, 60 points**, local mode; `test_rag_phase2.py`: **3 passed in 12.09 s** |
| Ollama inference | CPU `qwen2.5:3b` returned `READY` with `done=True` in **13.21 s** |
| Whisper / Piper | Whisper `base.en` loaded on CPU int8; Piper generated **34,560 samples at 22,050 Hz** |
| Voice tests | Initial run: 30 passed, 1 real STT homophone failure (`leaf` for `leave`). After setting `STT_BEAM_SIZE=5`: **31 passed in 25.21 s** |
| FastAPI | Uvicorn startup completed; `/api/health`, `/api/ready`, `/api/readiness`, `/api/voice/status` all HTTP 200. Readiness checks: Qdrant, LLM configured, LLM available, MCP all `true` |
| Live employee chat | `completed`: E102 annual 22/24, sick 11/12, WFH 11/12 remaining through real MCP/PostgreSQL |
| Live policy chat | `completed`: annual leave answer with three validated `POL-HR-001` section citations through Qdrant and real local Ollama |
| Compose | `docker compose config --quiet` passed; runtime not exercised because Docker engine is off |

## Windows adjustments and remaining work

- Added `python-multipart` and `av<19` to the existing `phase4` dependency group. The original code already decodes through PyAV; this matches that implementation.
- Added `scripts/setup_windows_dev.ps1` to create a separate PostgreSQL cluster and ignored `.env` with random, URL-safe development passwords. It binds PostgreSQL to localhost and leaves the installed service untouched. `.env` selects stdio MCP, embedded Qdrant, Ollama, CPU Whisper and local Piper.
- Set local `STT_BEAM_SIZE=5` because the real Piper to Whisper round trip at beam 1 misheard “annual leave” as “annual leaf” on this machine. The focused retest and complete voice module passed at beam 5.
- Extended `.gitignore` for model weights. Verified `.env`, `.venv`, `embedded_pg_data`, and `qdrant_storage` are ignored. No actual credentials or model weights were staged.
- Ollama's default CUDA runner timed out during its first load. Restarting with `OLLAMA_LLM_LIBRARY=cpu` produced real 3B inference. GPU acceleration remains unverified. Hugging Face reported degraded cache deduplication because Windows symlinks are disabled; models loaded without changing system settings.
- Phase 4 still needs its full spoken end-to-end evidence run, remaining documentation/configuration updates, and a Phase 4 report. `edge-tts` was not exercised. Docker runtime remains unverified. These do not block continuing Phase 4 with the native environment.

## Reproduce on this machine (PowerShell, from repository root)

```powershell
# First setup only: requires PostgreSQL 18 already installed and no existing .env.
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[phase1,phase2,phase4,test]" python-multipart "av<19"
.\scripts\setup_windows_dev.ps1

# Start the isolated PostgreSQL cluster and create its database on first run.
& 'C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe' -D '.\embedded_pg_data\dev' -l '.\embedded_pg_data\dev.log' -o '-p 55432 -h 127.0.0.1' -w start
Get-Content .env | Where-Object { $_ -match '^[A-Z_]+=' } | ForEach-Object {
    $p = $_.Split('=', 2); Set-Item -Path "env:$($p[0])" -Value $p[1]
}
$env:PGPASSWORD = $env:POSTGRES_PASSWORD
& 'C:\Program Files\PostgreSQL\18\bin\createdb.exe' -h 127.0.0.1 -p 55432 -U postgres helpdesk  # first run only
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m scripts.init_db

# Models, first run only. MiniLM downloads on the ingestion command.
$whisperDir = Join-Path $env:USERPROFILE '.cache\helpdesk-models\whisper'
New-Item -ItemType Directory -Path $whisperDir -Force | Out-Null
.\.venv\Scripts\python.exe -c "from faster_whisper import WhisperModel; import os; WhisperModel('base.en', device='cpu', compute_type='int8', download_root=os.path.join(os.environ['USERPROFILE'],'.cache','helpdesk-models','whisper'))"
$piperDir = Join-Path $env:USERPROFILE '.cache\helpdesk-models\piper'
New-Item -ItemType Directory -Path $piperDir -Force | Out-Null
$base = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/'
foreach ($name in 'en_US-lessac-medium.onnx','en_US-lessac-medium.onnx.json') {
    curl.exe -fL -o (Join-Path $piperDir $name) ($base + $name)
}
.\.venv\Scripts\python.exe -m scripts.ingest_policies

# In a separate PowerShell terminal, start the already installed local model.
$env:OLLAMA_LLM_LIBRARY = 'cpu'
ollama serve

# Then, in the project terminal:
.\.venv\Scripts\python.exe -m pytest backend/tests/test_db_init.py backend/tests/test_mcp_server.py -q
.\.venv\Scripts\python.exe -m pytest backend/tests/test_rag_phase2.py -q
.\.venv\Scripts\python.exe -m pytest backend/tests/test_voice_phase4.py -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Local source/config checkpoint commit: `27c4f5367bbddba79cf5bed47a4a0ecab2926247`. This report is committed in the following local commit. Nothing was pushed.
