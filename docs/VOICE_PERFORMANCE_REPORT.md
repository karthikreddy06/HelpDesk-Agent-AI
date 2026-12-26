# Focused voice latency pass — 2026-12-26

The user completed the physical microphone test in Chrome before this pass: recording, Whisper, a grounded annual-leave answer with three citations, and Piper playback worked. Whisper heard “North Wing Labs” for “Northwind Labs”; the agent still answered correctly. The exchange felt slow. This is a user-observed manual result; no microphone recording or user-measured stopwatch trace was supplied.

This pass used the archived synthetic policy-question WAV for reproducible stage profiling. It went through the genuine VoiceService, shared ChatService/LangGraph, embedded Qdrant/MiniLM, local Ollama `qwen2.5:3b`, Whisper `base.en`, and Piper. A fresh profiling process made two consecutive requests in each configuration. Timings use `perf_counter`; model initialization inside a stage is included in that stage. The first request is a *cold request after process setup*, not the entire server boot. The measured policy request does not call MCP; a separate real E102 leave-balance FastMCP stdio call took **2.150 s**.

| Stage (seconds) | Before cold | Before warm | After cold | After warm |
|---|---:|---:|---:|---:|
| Audio decode/validation | 2.488 | 0.093 | 0.159 | 0.092 |
| Whisper STT, including load | 5.647 (load 3.137) | 3.423 (load 1.490) | 3.713 (load 1.647) | 2.621 (load 0) |
| Qdrant/MiniLM retrieval | 67.077 | 0.019 | 15.459 | 0.021 |
| MCP | Not called | Not called | Not called | Not called |
| Ollama LLM generation | 38.843 | 30.579 | 20.567 | 7.025 |
| Piper TTS, including load | 9.764 (load 1.653) | 4.563 (load 0) | 3.198 (load 1.713) | 2.512 (load 0) |
| Other orchestration | 0.476 | 0.457 | 0.067 | 0.056 |
| **Total voice request** | **124.296** | **39.134** | **43.163** | **12.326** |
| Process RSS after request | 959.9 MiB | 984.1 MiB | 973.0 MiB | 991.9 MiB |

Both after requests returned `completed`, actual Whisper transcripts, 1–2 policy citations, and Piper audio. Answer text remained complete in the response. Before replies spoke 599/598 characters; after replies spoke 185/293 characters. The observed warm total fell **68.5%** in this pair of runs, but this is **not** a controlled causal speedup: the LLM generated different answer lengths and its measured time changed from 30.6 to 7.0 seconds; cold retrieval also benefited from OS/model caching. The directly targeted warm stages fell from **3.423 to 2.621 s** for STT and **4.563 to 2.512 s** for TTS. Additional requests could vary substantially. The reliable finding is that the CPU LLM dominates many warm requests; no 30–50% sustained improvement is claimed.

## Changes and decisions

- On this 16 GiB Windows workstation, the local ignored `.env` now sets `VOICE_SEQUENTIAL_MODELS=false` so Whisper stays loaded between requests. The default remains `true` for small-memory deployments. After two optimized requests, RSS was about 992 MiB; this is a short observation, not a long-run leak test.
- The local `.env` and `.env.example` set `TTS_MAX_CHARS=300`. The spoken excerpt now prefers a complete sentence. Citation markers are omitted from speech as before. The full grounded text answer, validated citation objects, authorization state, and ticket state are unchanged.
- A trusted `STT_INITIAL_PROMPT` setting supplies domain vocabulary. On the archived policy WAV, beam 5 without a hint transcribed “Northwint Labs”; a domain hint yielded “Northwind Labs,” although punctuation around “annual leave policy” changed. Beam 1 was slightly faster on this clip, but a previous real round trip misheard “leave” as “leaf” at beam 1. **Beam 5 remains configured** to protect accuracy. The hint is static configuration, never derived from uploaded speech.
- The RTX 2050 has 4 GiB VRAM and the driver reports 3,965 MiB free. A separate Ollama 0.40.25 probe loaded `qwen2.5:3b` on GPU through Vulkan (about 2,143 MiB used), but a 25-token request timed out after 90 seconds. The probe was stopped and the working CPU service retained. CTranslate2 4.9.4 loaded the Whisper CUDA model, but transcription failed because `cublas64_12.dll` was unavailable. No CUDA packages or model weights were downloaded; GPU acceleration is **not enabled or verified**.
- The application continues to use the same voice-to-ChatService pipeline and server-held confirmation. The first test run found an expectation error in the new sentence test (Piper expands “HR” to “H R”); the assertion was corrected without changing production behavior.

## Regression and limitations

The affected Phase 4 voice test module passed **36/36** in 42.49 s after the assertion correction; Ruff reported **All checks passed** on the modified backend files. No full backend or frontend suite was repeated. The Phase 6 tests and six prior voice acceptance exchanges remain separate evidence. Physical microphone success is user-reported; the static vocabulary hint was evaluated on archived synthetic audio, not the user's original recording. TTS begins only after the full text answer is generated, so the LLM remains the principal latency source. Do not expose the synthetic demo app outside localhost.

FastAPI was restarted with the new local settings. `/api/health` returned HTTP 200; `/api/ready` returned `ready: true` with Qdrant, LLM configuration/availability and MCP all true; `/api/voice/status` reported `max_chars: 300` and `sequential_models: false`. The frontend still returned HTTP 200 at `http://127.0.0.1:5173`.

Local configuration can be reverted by setting `VOICE_SEQUENTIAL_MODELS=true`, clearing `STT_INITIAL_PROMPT`, and restoring `TTS_MAX_CHARS=600` in ignored `.env`, then restarting FastAPI. `STT_BEAM_SIZE=5`, CPU `int8` Whisper, CPU Ollama, and local Piper remain the validated providers.
