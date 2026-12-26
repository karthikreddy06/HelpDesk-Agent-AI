# Authenticated voice release profile

Real archived policy WAV; E102 authenticated identity; shared ChatService/LangGraph; real Whisper, RAG, LLM, and Piper.
The two stage-profile requests used a temporary copy of the embedded Qdrant index because the
live API holds the original index lock. They called the backend service directly with a trusted
E102 identity. A separate request through HTTP cookie authentication is reported below.
Configuration: primary `groq` / `openai/gpt-oss-20b`, fallback `qwen2.5:3b`, timeout 20.0s.

| Request | Status | Actual answer provider | Citations | Audio | Decode | STT | Retrieval | MCP | LLM | TTS | Other | Total |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| first | completed | groq | 3 | True | 0.090 | 2.223 | 10.722 | 0.000 | 1.121 | 1.066 | 0.354 | 15.575 |
| warm | completed | groq | 3 | True | 0.015 | 0.918 | 0.017 | 0.000 | 0.943 | 0.439 | 0.379 | 2.711 |

The policy question did not require MCP; the measured MCP stage is therefore zero. A separate
real E102 FastMCP stdio annual-balance call took **1.501 s** and returned one result without an
error. A warm live HTTP request with E102 login, session cookie and CSRF token took **2.411 s**:
HTTP 200, `completed`, actual `groq` answer provider in the sanitized trace, three citations,
Piper selected, and an audio URL present.

The earlier 51.88 s voice result did not capture its individual LLM provider or stage timings.
The existing backend log contains two `LLM provider failed: groq` events, but has no timestamps
linking either event to that exact request. The 20 s Groq timeout followed by CPU Ollama fallback
could plausibly account for much of the delay. Cold retrieval/model loading and response length
also vary. Current configuration still routes Groq first with Ollama fallback; no routing or
configuration regression was confirmed, so provider behavior was not changed.
