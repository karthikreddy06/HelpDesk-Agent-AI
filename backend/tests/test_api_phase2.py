"""FastAPI health, demo session, chat, citation, and readiness contracts."""
from __future__ import annotations

from app.api import ChatService, DemoSessionStore, create_app
from fastapi.testclient import TestClient


def _app():
    async def runner(state):
        return {
            "answer": "Annual leave is 24 days. [POL-HR-001#annual#0]",
            "citations": [{"citation_id": "POL-HR-001#annual#0"}],
            "trace": [{"node": "test", "contact": "person@example.com"}],
            "status": "completed",
            "intent": "policy",
        }

    async def ready():
        return {"ready": True, "checks": {"qdrant": True, "mcp": True, "llm_configured": True}}

    service = ChatService(store=DemoSessionStore(), runner=runner)
    return create_app(chat_service=service, readiness=ready)


def test_health_demo_chat_and_citation_endpoints():
    client = TestClient(_app())
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/ready").status_code == 200

    session = client.post("/api/demo/session", json={}).json()
    assert session["employee_id"] == "E102"
    assert session["demo"] is True
    chat = client.post(
        "/api/chat",
        json={"session_id": session["session_id"], "message": "What is the annual leave policy?"},
    )
    assert chat.status_code == 200
    body = chat.json()
    assert body["status"] == "completed"
    assert body["citations"][0]["citation_id"] == "POL-HR-001#annual#0"
    assert "person@example.com" not in str(body["trace"])
    citations = client.get(f"/api/citations/{session['session_id']}")
    assert citations.status_code == 200
    assert citations.json()["citations"] == body["citations"]


def test_demo_session_rejects_unapproved_identity():
    client = TestClient(_app())
    response = client.post("/api/demo/session", json={"employee_id": "E999"})
    assert response.status_code == 400


def test_validation_error_does_not_echo_submitted_values():
    client = TestClient(_app())
    response = client.post("/api/chat", json={"message": ""})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request."}


def test_readiness_failure_is_structured():
    async def not_ready():
        return {"ready": False, "checks": {"qdrant": False}}

    client = TestClient(create_app(chat_service=ChatService(runner=None), readiness=not_ready))
    response = client.get("/api/readiness")
    assert response.status_code == 503
    assert response.json()["ready"] is False
