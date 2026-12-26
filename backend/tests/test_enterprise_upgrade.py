"""Real PostgreSQL tests for employee sessions and owner-scoped resources."""
from __future__ import annotations

import pytest
from app.api import ChatService, create_app
from app.config import reset_settings
from app.db import connection
from app.db.connection import get_connection
from argon2 import PasswordHasher
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def clear_settings_after_test():
    yield
    reset_settings()
    connection._settings = None


def _client(monkeypatch, app_dsn, super_dsn):
    monkeypatch.setenv("POSTGRES_DSN", app_dsn)
    monkeypatch.setenv("AUTH_MODE", "employee")
    monkeypatch.setenv("APP_ENV", "development")
    reset_settings()
    connection._settings = None
    with get_connection(super_dsn) as conn:
        for employee_id in ("E102", "E105"):
            conn.execute("""INSERT INTO employee_credentials(employee_id,password_hash,is_demo)
                VALUES(%s,%s,TRUE) ON CONFLICT(employee_id) DO UPDATE SET password_hash=EXCLUDED.password_hash""",
                (employee_id, PasswordHasher().hash("TestPassword!")))
        conn.commit()

    async def runner(state):
        return {"answer": f"Hello {state['employee_id']}", "status": "completed", "citations": []}

    return TestClient(create_app(chat_service=ChatService(runner=runner)))


def _login(client, employee_id):
    response = client.post("/api/auth/login", json={"identifier": employee_id, "password": "TestPassword!"})
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def test_auth_sessions_and_csrf(monkeypatch, app_dsn, super_dsn):
    with _client(monkeypatch, app_dsn, super_dsn) as client:
        assert client.get("/api/conversations").status_code == 401
        assert client.post("/api/auth/login", json={"identifier": "E102", "password": "bad"}).status_code == 401
        headers = _login(client, "E102")
        assert client.get("/api/auth/me").json()["employee"]["employee_id"] == "E102"
        assert client.post("/api/conversations").status_code == 403
        assert client.post("/api/conversations", headers=headers).status_code == 200
        assert client.post("/api/auth/logout", headers=headers).status_code == 200
        assert client.get("/api/auth/me").status_code == 401


def test_owner_scoped_chat_conversations_and_tickets(monkeypatch, app_dsn, super_dsn):
    with _client(monkeypatch, app_dsn, super_dsn) as first:
        h102 = _login(first, "E102")
        created = first.post("/api/conversations", headers=h102).json()
        identifier = created["conversation_id"]
        assert first.post("/api/chat", headers=h102, json={"session_id": identifier, "message": "Hello"}).json()["employee_id"] == "E102"
        assert len(first.get(f"/api/conversations/{identifier}").json()["messages"]) == 2
        assert first.patch(f"/api/conversations/{identifier}", headers=h102, json={"title": "My question"}).status_code == 200
        assert first.post("/api/chat", headers=h102, json={"session_id": identifier, "message": "Hello", "employee_id": "E105"}).status_code == 403
        assert first.get("/api/demo/session/" + identifier).status_code == 404
        with _client(monkeypatch, app_dsn, super_dsn) as second:
            h105 = _login(second, "E105")
            assert second.get(f"/api/conversations/{identifier}").status_code == 404
            assert second.patch(f"/api/conversations/{identifier}", headers=h105, json={"title": "Stolen"}).status_code == 404
            assert second.delete(f"/api/conversations/{identifier}", headers=h105).status_code == 404
            assert second.get("/api/citations/" + identifier).status_code == 404
            assert all(item["ticket_id"] not in {t["ticket_id"] for t in first.get("/api/tickets").json()} for item in second.get("/api/tickets").json())
            first_ticket = first.get('/api/tickets').json()[0]['ticket_id']
            assert second.get('/api/tickets/' + first_ticket).status_code == 404
        assert first.delete(f"/api/conversations/{identifier}", headers=h102).status_code == 200
        assert first.get(f"/api/conversations/{identifier}").status_code == 404


def test_expiration_rate_limit_and_voice_auth(monkeypatch, app_dsn, super_dsn):
    with _client(monkeypatch, app_dsn, super_dsn) as client:
        assert client.post('/api/voice/chat', files={'file': ('x.wav', b'RIFF', 'audio/wav')}).status_code == 401
        headers = _login(client, 'E102')
        token = client.cookies.get('helpdesk_session')
        from app.enterprise import _hash
        with get_connection() as conn:
            conn.execute("UPDATE auth_sessions SET expires_at=now() - interval '1 second' WHERE token_hash=%s", (_hash(token),))
            conn.commit()
        assert client.get('/api/auth/me').status_code == 401
        assert client.post('/api/conversations', headers=headers).status_code == 401
        for _ in range(5):
            assert client.post('/api/auth/login', json={'identifier': 'E105', 'password': 'wrong'}).status_code == 401
        assert client.post('/api/auth/login', json={'identifier': 'E105', 'password': 'TestPassword!'}).status_code == 401


def test_production_refuses_synthetic_password(monkeypatch, app_dsn, super_dsn):
    with _client(monkeypatch, app_dsn, super_dsn) as client:
        monkeypatch.setenv('APP_ENV', 'production')
        reset_settings()
        assert client.post('/api/auth/login', json={'identifier': 'E102', 'password': 'TestPassword!'}).status_code == 401
