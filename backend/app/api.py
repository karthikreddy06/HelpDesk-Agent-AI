"""FastAPI application and reusable demo chat pipeline (no voice/frontend)."""
from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from app.agent.graph import build_graph
from app.config import get_settings
from app.security.pii import redact_pii, redact_text
from app.security.trace import sanitize_error, sanitize_trace
from app.security.validation import validate_employee_id

logger = logging.getLogger("helpdesk.api")

# Module-level form/upload singletons (FastAPI reads these from the signature).
_AUDIO_UPLOAD = File(default=None)
_SESSION_FORM = Form(default=None)
_EMPLOYEE_FORM = Form(default=None)
_SPEAK_FORM = Form(default=True)


class DemoSessionRequest(BaseModel):
    employee_id: str | None = None


class DemoSessionResponse(BaseModel):
    session_id: str
    employee_id: str
    demo: bool = True
    warning: str = "Demo identity selection only; this is not real authentication."


class ChatRequest(BaseModel):
    session_id: str | None = None
    employee_id: str | None = None  # demo selector only; never sent to MCP tools
    message: str = Field(min_length=1, max_length=4000)
    confirmed: bool = False


class ChatResponse(BaseModel):
    session_id: str
    employee_id: str
    answer: str
    citations: list[dict] = Field(default_factory=list)
    trace: list[dict] = Field(default_factory=list)
    refusal: str | None = None
    status: str
    pending_ticket: dict | None = None
    awaiting_confirmation: bool = False
    error: dict | None = None
    intent: str | None = None


class SpeakRequest(BaseModel):
    """Replay a sanitized assistant answer as speech."""

    text: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None


class SpeakResponse(BaseModel):
    audio_id: str
    audio_url: str
    media_type: str
    format: str
    provider: str
    characters: int
    duration_seconds: float | None = None


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=256)


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)


@dataclass
class DemoSession:
    session_id: str
    employee_id: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    pending_ticket: dict | None = None
    citations: list[dict] = field(default_factory=list)


class DemoSessionStore:
    """Small in-memory demo store; not a production session/auth system."""

    def __init__(self):
        self._sessions: dict[str, DemoSession] = {}
        self._lock = Lock()

    def create(self, employee_id: str | None = None) -> DemoSession:
        settings = get_settings()
        if settings.is_production:
            raise ValueError("Demo sessions are disabled in production until trusted authentication is configured.")
        selected = (employee_id or settings.demo_employee_id).upper()
        if not validate_employee_id(selected):
            raise ValueError("Invalid demo employee ID.")
        if selected not in settings.allowed_demo_employees:
            raise ValueError("That demo employee ID is not enabled.")
        if settings.mcp_transport != "stdio" and selected != settings.demo_employee_id:
            raise ValueError("This deployment has one server-bound demo identity.")
        session = DemoSession(session_id=str(uuid.uuid4()), employee_id=selected)
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> DemoSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(session_id)
        return session

    def update(self, session: DemoSession, result: dict) -> None:
        with self._lock:
            if result.get("intent") == "ticket_create" and result.get("status") == "completed":
                session.pending_ticket = None
            elif result.get("awaiting_confirmation") or result.get("pending_ticket"):
                session.pending_ticket = result.get("pending_ticket")
            session.citations = result.get("citations", [])


async def default_readiness() -> dict:
    """Check real Qdrant, LLM configuration, and MCP discovery without secrets."""
    from app.agent.llm import get_default_llm
    from app.mcp.client import MCPClient
    from app.rag.retrieve import get_default_rag

    settings = get_settings()
    checks: dict[str, bool] = {}
    try:
        checks["qdrant"] = get_default_rag().is_ready()
    except Exception:
        checks["qdrant"] = False
    try:
        router = get_default_llm()
        status = router.status()
        checks["llm_configured"] = bool(status["configured_candidates"])
        checks["llm_available"] = bool(
            await asyncio.to_thread(router.available_candidates)
        )
    except Exception:
        checks["llm_configured"] = False
        checks["llm_available"] = False
    try:
        tools = await asyncio.wait_for(
            MCPClient(settings).list_tools(settings.demo_employee_id),
            timeout=settings.mcp_timeout,
        )
        checks["mcp"] = len(tools) >= 5
    except Exception:
        checks["mcp"] = False
    return {"ready": all(checks.values()), "checks": checks}


class ChatService:
    """Reusable text pipeline; a future voice transcript can call this directly."""

    def __init__(self, *, store: DemoSessionStore | None = None, runner: Callable | None = None):
        self.store = store or DemoSessionStore()
        self._runner = runner
        self._graph = None

    async def _run_graph(self, state: dict) -> dict:
        if self._graph is None:
            self._graph = build_graph()
        return await self._graph.ainvoke(state)

    async def chat(self, request: ChatRequest, *, authenticated_employee_id: str | None = None,
                   channel: str = "text") -> ChatResponse:
        employee_mode = get_settings().auth_mode == "employee"
        if employee_mode:
            from app import enterprise

            if not authenticated_employee_id or request.employee_id:
                raise HTTPException(status_code=403, detail="Employee identity is session-bound.")
            saved = enterprise.conversation(authenticated_employee_id, request.session_id,
                                            create=not request.session_id)
            if not saved:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            session = DemoSession(session_id=saved["conversation_id"],
                                  employee_id=authenticated_employee_id,
                                  pending_ticket=saved["pending_ticket"], citations=saved["citations"])
        elif request.session_id:
            try:
                session = self.store.get(request.session_id)
            except KeyError:
                raise HTTPException(status_code=404, detail="Demo session not found.") from None
            if request.employee_id and request.employee_id.upper() != session.employee_id:
                raise HTTPException(status_code=400, detail="Demo session identity cannot be changed.")
        else:
            try:
                session = self.store.create(request.employee_id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None

        if (
            session.pending_ticket
            and request.message.strip().lower() in {"no", "cancel", "cancelled", "canceled"}
        ):
            session.pending_ticket = None
            result = {
                "answer": "Ticket creation cancelled.",
                "status": "clarification",
                "citations": [],
                "trace": [{"node": "ticket_confirmation", "cancelled": True}],
                "intent": "ticket_create",
            }
        else:
            initial = {
                "session_id": session.session_id,
                "employee_id": session.employee_id,
                "message": request.message,
                # A client cannot self-confirm an arbitrary ticket: confirmation
                # only counts when the server holds a pending ticket for this
                # session that the user is actually confirming.
                "confirmed": bool(request.confirmed and session.pending_ticket),
                "pending_ticket": session.pending_ticket,
                "trace": [],
            }
            try:
                result = await (self._runner or self._run_graph)(initial)
            except Exception:
                logger.error("Chat pipeline failed")
                result = {
                    "answer": "I could not complete that request. Please try again or contact support.",
                    "status": "failed",
                    "error": {"code": "chat_failure", "message": "The chat pipeline failed safely."},
                    "citations": [],
                    "trace": [{"node": "chat", "error": "chat_failure"}],
                    "intent": "unknown",
                }
        self.store.update(session, result)
        safe_result = dict(result) if isinstance(result, dict) else {}
        # Allowlist trace/error shapes first, then redact remaining text. The
        # graph already does this at its own boundary; the API repeats it so a
        # custom runner cannot widen the response surface.
        safe_result["trace"] = sanitize_trace(safe_result.get("trace"))
        if safe_result.get("error") is not None:
            safe_result["error"] = sanitize_error(safe_result.get("error"))
        safe_result = redact_pii(safe_result)
        response = self._response(session, safe_result)
        if employee_mode:
            from app import enterprise

            enterprise.save_exchange(session.employee_id, session.session_id,
                                     redact_text(request.message), response.model_dump(), channel)
        return response

    async def process_transcript(
        self, session_id: str, transcript: str, *, confirmed: bool = False
    ) -> ChatResponse:
        """Reusable voice-entry point; voice capture itself is not Phase 2 scope."""
        return await self.chat(
            ChatRequest(session_id=session_id, message=transcript, confirmed=confirmed)
        )

    @staticmethod
    def _response(session: DemoSession, safe_result: dict) -> ChatResponse:
        return ChatResponse(
            session_id=session.session_id,
            employee_id=session.employee_id,
            answer=safe_result.get("answer", "I could not complete that request."),
            citations=safe_result.get("citations", []),
            trace=safe_result.get("trace", []),
            refusal=safe_result.get("refusal"),
            status=safe_result.get("status", "completed"),
            pending_ticket=safe_result.get("pending_ticket"),
            awaiting_confirmation=bool(safe_result.get("awaiting_confirmation", False)),
            error=safe_result.get("error"),
            intent=safe_result.get("intent"),
        )


def create_app(
    *,
    chat_service: ChatService | None = None,
    readiness: Callable | None = None,
    voice_service: Callable | None = None,
) -> FastAPI:
    app = FastAPI(title="HelpDesk-Agent-AI", version="0.4.0")
    service = chat_service or ChatService()
    readiness_check = readiness or default_readiness
    app.state.chat_service = service
    # Injected in tests; otherwise built lazily from the real speech models.
    app.state.voice_service_factory = voice_service

    def _employee(request: Request, *, csrf: bool = False) -> str:
        from app import enterprise

        if get_settings().auth_mode != "employee":
            raise HTTPException(status_code=404, detail="Employee login is disabled.")
        token = request.cookies.get(enterprise.COOKIE)
        employee_id = enterprise.session_employee(token)
        if not employee_id:
            raise HTTPException(status_code=401, detail="Authentication required.")
        if csrf and not secrets.compare_digest(request.headers.get("x-csrf-token", ""),
                                                enterprise.csrf_token(token)):
            raise HTTPException(status_code=403, detail="Invalid CSRF token.")
        return employee_id

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        # FastAPI's default validation response can echo submitted values.
        return JSONResponse(status_code=422, content={"detail": "Invalid request."})

    @app.get("/api/health")
    async def health() -> dict:
        return {"status": "ok", "service": "helpdesk-agent-ai", "phase": 2}

    @app.get("/api/ready")
    @app.get("/api/readiness")
    async def ready():
        try:
            result = await readiness_check()
        except Exception:
            logger.error("Readiness check failed")
            result = {"ready": False, "checks": {"error": False}}
        return JSONResponse(result, status_code=200 if result.get("ready") else 503)

    @app.post("/api/auth/login")
    async def login(payload: LoginRequest, request: Request, response: Response):
        from app import enterprise

        if get_settings().auth_mode != "employee":
            raise HTTPException(status_code=404, detail="Employee login is disabled.")
        result = enterprise.authenticate(payload.identifier, payload.password,
                                         request.client.host if request.client else "local")
        if not result:
            raise HTTPException(status_code=401, detail="Invalid credentials.")
        token, profile = result
        response.set_cookie(enterprise.COOKIE, token, httponly=True, samesite="lax",
                            secure=get_settings().is_production, max_age=8 * 3600, path="/")
        return {"employee": profile, "csrf_token": enterprise.csrf_token(token)}

    @app.get("/api/auth/me")
    async def me(request: Request):
        from app import enterprise

        employee_id = _employee(request)
        return {"employee": enterprise.profile(employee_id),
                "csrf_token": enterprise.csrf_token(request.cookies[enterprise.COOKIE])}

    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        from app import enterprise

        _employee(request, csrf=True)
        enterprise.revoke(request.cookies[enterprise.COOKIE])
        response.delete_cookie(enterprise.COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/profile")
    async def my_profile(request: Request):
        from app import enterprise

        return enterprise.profile(_employee(request))

    @app.get("/api/conversations")
    async def list_conversations(request: Request):
        from app import enterprise

        return enterprise.conversations(_employee(request))

    @app.post("/api/conversations")
    async def new_conversation(request: Request):
        from app import enterprise

        return enterprise.conversation(_employee(request, csrf=True), create=True)

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, request: Request):
        from app import enterprise

        owner = _employee(request)
        item = enterprise.conversation(owner, conversation_id)
        if not item:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {**item, "messages": enterprise.messages(owner, conversation_id)}

    @app.patch("/api/conversations/{conversation_id}")
    async def rename_conversation(conversation_id: str, payload: RenameRequest, request: Request):
        from app import enterprise

        if not enterprise.rename(_employee(request, csrf=True), conversation_id, payload.title):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"ok": True}

    @app.delete("/api/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str, request: Request):
        from app import enterprise

        if not enterprise.delete(_employee(request, csrf=True), conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"ok": True}

    @app.get("/api/tickets")
    async def my_tickets(request: Request):
        from app import enterprise

        return enterprise.tickets(_employee(request))

    @app.get("/api/tickets/{ticket_id}")
    async def my_ticket(ticket_id: str, request: Request):
        from app import enterprise

        item = enterprise.ticket(_employee(request), ticket_id)
        if not item:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        return item

    @app.post("/api/demo/session", response_model=DemoSessionResponse)
    async def demo_session(request: DemoSessionRequest) -> DemoSessionResponse:
        if get_settings().auth_mode == "employee":
            raise HTTPException(status_code=404, detail="Demo sessions are disabled.")
        try:
            session = service.store.create(request.employee_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return DemoSessionResponse(session_id=session.session_id, employee_id=session.employee_id)

    @app.get("/api/demo/session/{session_id}", response_model=DemoSessionResponse)
    async def get_demo_session(session_id: str) -> DemoSessionResponse:
        if get_settings().auth_mode == "employee":
            raise HTTPException(status_code=404, detail="Demo sessions are disabled.")
        try:
            session = service.store.get(session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Demo session not found.") from None
        return DemoSessionResponse(session_id=session.session_id, employee_id=session.employee_id)

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest, http_request: Request) -> ChatResponse:
        owner = _employee(http_request, csrf=True) if get_settings().auth_mode == "employee" else None
        return await service.chat(request, authenticated_employee_id=owner)

    @app.get("/api/citations/{session_id}")
    async def citations_for_session(session_id: str, request: Request) -> dict:
        if get_settings().auth_mode == "employee":
            from app import enterprise

            saved = enterprise.conversation(_employee(request), session_id)
            if not saved:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            return {"session_id": session_id, "citations": saved["citations"]}
        try:
            session = service.store.get(session_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Demo session not found.") from None
        return {"session_id": session_id, "citations": redact_pii(session.citations)}

    @app.get("/api/citations")
    async def citations_by_query(session_id: str, request: Request) -> dict:
        return await citations_for_session(session_id, request)

    # ------------------------------------------------------------------
    # Phase 4: real two-way voice. These endpoints add no agent logic: a
    # transcript is passed to the same ChatService used by /api/chat, so
    # session identity, authorization, injection screening, PII redaction,
    # domain restriction, citations, and session-bound ticket confirmation
    # are enforced identically. Only sanitized answers reach the synthesizer.
    # ------------------------------------------------------------------
    def _voice():
        factory = app.state.voice_service_factory
        if factory is not None:
            return factory(service)
        from app.voice.pipeline import get_voice_service

        return get_voice_service(service)

    def _voice_error(exc: Exception) -> JSONResponse:
        from app.security.trace import sanitize_error

        payload = sanitize_error({"code": getattr(exc, "code", "voice_failure"), "message": str(exc)})
        return JSONResponse(status_code=_voice_status_code(payload["code"]), content={"detail": payload})

    def _voice_status_code(code: str) -> int:
        if code in {"empty_audio", "invalid_audio", "corrupt_audio", "unsupported_format",
                    "audio_too_large", "audio_too_long", "audio_too_short", "silent_audio",
                    "tts_empty_text"}:
            return 400
        if code in {"voice_disabled", "tts_disabled"}:
            return 503
        if code in {"stt_unavailable", "tts_unavailable"}:
            return 503
        if code in {"stt_timeout", "tts_timeout"}:
            return 504
        return 500

    async def _read_upload(file: UploadFile | None) -> tuple[bytes, str | None]:
        settings = get_settings()
        if file is None:
            raise HTTPException(status_code=400, detail="No audio was received.")
        data = await file.read(settings.voice_max_bytes + 1)
        if len(data) > settings.voice_max_bytes:
            raise HTTPException(status_code=413, detail="The audio file is too large.")
        return data, file.content_type

    @app.get("/api/voice/status")
    async def voice_status(request: Request) -> dict:
        """Speech availability for the UI. Booleans and names only, no secrets."""
        if get_settings().auth_mode == "employee":
            _employee(request)
        try:
            return _voice().status()
        except Exception:
            logger.error("Voice status check failed")
            return {"enabled": False, "stt": {"available": False}, "tts": {"available": False}}

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(request: Request, file: UploadFile | None = _AUDIO_UPLOAD):
        """Validate and transcribe uploaded audio. No agent call is made."""
        from app.voice.audio import AudioValidationError
        from app.voice.stt import STTError

        if get_settings().auth_mode == "employee":
            _employee(request, csrf=True)

        try:
            data, content_type = await _read_upload(file)
            return redact_pii(await _voice().transcribe(data, content_type))
        except HTTPException:
            raise
        except (AudioValidationError, STTError) as exc:
            return _voice_error(exc)
        except Exception:
            logger.error("Voice transcription failed")
            return JSONResponse(
                status_code=500,
                content={"detail": {"code": "voice_failure", "message": "The voice request could not be completed."}},
            )

    @app.post("/api/voice/speak")
    async def voice_speak(request: SpeakRequest, http_request: Request):
        """Speak already-sanitized text (used for replaying an assistant answer)."""
        from app.voice.tts import TTSError

        if get_settings().auth_mode == "employee":
            from app import enterprise

            owner = _employee(http_request, csrf=True)
            if not request.session_id or not enterprise.conversation(owner, request.session_id):
                raise HTTPException(status_code=404, detail="Conversation not found.")
        if not request.session_id:
            raise HTTPException(status_code=400, detail="A demo session is required for audio playback.")
        if get_settings().auth_mode != "employee":
            try:
                service.store.get(request.session_id)
            except KeyError:
                raise HTTPException(status_code=404, detail="Demo session not found.") from None
        safe_text = redact_text(request.text)
        try:
            result = await _voice().speak(safe_text, session_id=request.session_id)
            return SpeakResponse(**result)
        except TTSError as exc:
            return _voice_error(exc)
        except Exception:
            logger.error("Speech synthesis failed")
            return JSONResponse(
                status_code=500,
                content={"detail": {"code": "voice_failure", "message": "The voice request could not be completed."}},
            )

    @app.get("/api/voice/audio/{audio_id}")
    async def voice_audio(audio_id: str, request: Request, session_id: str | None = None):
        """Playable synthesized reply, held in memory for a short time only."""
        record = _voice().store.get(audio_id)
        if record is None or not session_id or record.session_id != session_id:
            raise HTTPException(status_code=404, detail="Audio not found or expired.")
        if get_settings().auth_mode == "employee":
            from app import enterprise

            if not enterprise.conversation(_employee(request), session_id):
                raise HTTPException(status_code=404, detail="Audio not found or expired.")
        else:
            try:
                service.store.get(session_id)
            except KeyError:
                raise HTTPException(status_code=404, detail="Audio not found or expired.") from None
        return Response(
            content=record.data,
            media_type=record.media_type,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/voice/chat")
    async def voice_chat(
        request: Request,
        file: UploadFile | None = _AUDIO_UPLOAD,
        session_id: str | None = _SESSION_FORM,
        employee_id: str | None = _EMPLOYEE_FORM,
        speak_reply: bool = _SPEAK_FORM,
    ):
        """Audio question in, secured agent answer out, with spoken audio reply."""
        from app.voice.audio import AudioValidationError
        from app.voice.stt import STTError

        owner = _employee(request, csrf=True) if get_settings().auth_mode == "employee" else None

        try:
            data, content_type = await _read_upload(file)
            if owner and employee_id is not None:
                raise HTTPException(status_code=403, detail="Employee identity is session-bound.")
            if employee_id is not None and not validate_employee_id(employee_id.upper()):
                # Never accept a caller-supplied identity that is not a valid demo ID.
                raise HTTPException(status_code=400, detail="Invalid demo employee ID.")
            result = await _voice().chat(
                data=data,
                content_type=content_type,
                session_id=session_id,
                employee_id=employee_id.upper() if employee_id else None,
                speak_reply=bool(speak_reply),
                authenticated_employee_id=owner,
            )
            # The response has already passed through the graph and API
            # boundaries; redact once more so no path can widen the surface.
            safe = redact_pii(result)
            safe["trace"] = sanitize_trace(safe.get("trace"))
            if safe.get("error") is not None:
                safe["error"] = sanitize_error(safe.get("error"))
            return safe
        except HTTPException:
            raise
        except (AudioValidationError, STTError) as exc:
            return _voice_error(exc)
        except Exception:
            logger.error("Voice chat failed")
            return JSONResponse(
                status_code=500,
                content={"detail": {"code": "voice_failure", "message": "The voice request could not be completed."}},
            )

    return app


app = create_app()
