"""Employee authentication and owner-scoped PostgreSQL persistence."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db.connection import get_connection

COOKIE = "helpdesk_session"
_hasher = PasswordHasher()
_dummy_hash = _hasher.hash("invalid-password-placeholder")
_attempts: dict[str, list[float]] = defaultdict(list)
_attempt_lock = Lock()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return hmac.new(token.encode(), b"helpdesk-csrf-v1", hashlib.sha256).hexdigest()


def _row(row):
    if row is None:
        return None
    return {key: value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, uuid.UUID) else value for key, value in row.items()}


def authenticate(identifier: str, password: str, ip: str) -> tuple[str, dict] | None:
    key = f"{ip}:{identifier.strip().lower()[:160]}"
    now = time.monotonic()
    with _attempt_lock:
        _attempts[key] = [t for t in _attempts[key] if now - t < 300]
        if len(_attempts[key]) >= 5:
            return None
        _attempts[key].append(now)
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT c.employee_id, c.password_hash, c.is_demo
                FROM employee_credentials c JOIN employees e USING(employee_id)
                WHERE upper(e.employee_id)=upper(%s) OR lower(e.email)=lower(%s)""",
                (identifier.strip(), identifier.strip()))
            row = cur.fetchone()
        try:
            valid = _hasher.verify(row["password_hash"] if row else _dummy_hash, password)
        except (VerifyMismatchError, VerificationError):
            valid = False
        if not row or not valid or (get_settings().is_production and row["is_demo"]):
            return None
        token = secrets.token_urlsafe(32)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""INSERT INTO auth_sessions(token_hash, employee_id, expires_at)
                VALUES(%s,%s,%s)""", (_hash(token), row["employee_id"], datetime.now(UTC) + timedelta(hours=8)))
        conn.commit()
    with _attempt_lock:
        _attempts.pop(key, None)
    return token, profile(row["employee_id"])


def session_employee(token: str | None) -> str | None:
    if not token or len(token) > 256:
        return None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT employee_id FROM auth_sessions
            WHERE token_hash=%s AND expires_at>now() AND revoked_at IS NULL""", (_hash(token),))
        row = cur.fetchone()
    return row[0] if row else None


def revoke(token: str) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE auth_sessions SET revoked_at=now() WHERE token_hash=%s", (_hash(token),))
        conn.commit()


def profile(employee_id: str) -> dict:
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT e.employee_id,e.full_name,e.email,e.role,d.name AS department
            FROM employees e LEFT JOIN departments d USING(department_id)
            WHERE e.employee_id=%s""", (employee_id,))
        row = cur.fetchone()
    return _row(row)


def conversation(employee_id: str, conversation_id: str | None = None, *, create: bool = False):
    try:
        identifier = uuid.UUID(conversation_id) if conversation_id else uuid.uuid4()
    except ValueError:
        return None
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        if create and not conversation_id:
            cur.execute("INSERT INTO conversations(conversation_id,employee_id) VALUES(%s,%s)", (identifier, employee_id))
        cur.execute("""SELECT conversation_id, employee_id, title, pending_ticket, citations, created_at, updated_at
            FROM conversations WHERE conversation_id=%s AND employee_id=%s""", (identifier, employee_id))
        row = cur.fetchone()
        conn.commit()
    return _row(row)


def conversations(employee_id: str) -> list[dict]:
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT conversation_id,title,created_at,updated_at FROM conversations
            WHERE employee_id=%s ORDER BY updated_at DESC LIMIT 100""", (employee_id,))
        rows = cur.fetchall()
    return [_row(row) for row in rows]


def messages(employee_id: str, conversation_id: str) -> list[dict] | None:
    if not conversation(employee_id, conversation_id):
        return None
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT message_id,role,channel,content,citations,status,created_at
            FROM conversation_messages WHERE conversation_id=%s ORDER BY message_id LIMIT 200""", (conversation_id,))
        rows = cur.fetchall()
    items = [_row(row) for row in rows]
    for item in items:
        if item["content"].startswith("J:"):
            item["content"] = json.loads(item["content"][2:])
    return items


def rename(employee_id: str, conversation_id: str, title: str) -> bool:
    with get_connection() as conn:
        row = conn.execute("""UPDATE conversations SET title=%s,updated_at=now()
            WHERE conversation_id=%s AND employee_id=%s RETURNING conversation_id""",
            (title.strip()[:100].encode("cp1252", "replace").decode("cp1252"), conversation_id, employee_id)).fetchone()
        conn.commit()
    return bool(row)


def delete(employee_id: str, conversation_id: str) -> bool:
    with get_connection() as conn:
        row = conn.execute("DELETE FROM conversations WHERE conversation_id=%s AND employee_id=%s RETURNING conversation_id",
            (conversation_id, employee_id)).fetchone()
        conn.commit()
    return bool(row)


def save_exchange(employee_id: str, conversation_id: str, message: str, response: dict, channel: str) -> None:
    # Values arrive after the existing API redaction boundary. No traces, raw audio, or hidden state is stored.
    with get_connection() as conn, conn.transaction():
            row = conn.execute("SELECT title FROM conversations WHERE conversation_id=%s AND employee_id=%s FOR UPDATE",
                (conversation_id, employee_id)).fetchone()
            if not row:
                raise ValueError("Conversation not found")
            conn.execute("""INSERT INTO conversation_messages(conversation_id,role,channel,content)
                VALUES(%s,'user',%s,%s)""", (conversation_id, channel, "J:" + json.dumps(message, ensure_ascii=True)))
            conn.execute("""INSERT INTO conversation_messages(conversation_id,role,channel,content,citations,status)
                VALUES(%s,'assistant',%s,%s,%s,%s)""",
                (conversation_id, channel, "J:" + json.dumps(response["answer"], ensure_ascii=True), Jsonb(response.get("citations", [])), response.get("status")))
            pending = response.get("pending_ticket") if response.get("awaiting_confirmation") else None
            title = message.strip()[:80].encode("cp1252", "replace").decode("cp1252") if row[0] == "New conversation" else row[0]
            conn.execute("""UPDATE conversations SET title=%s,pending_ticket=%s,citations=%s,updated_at=now()
                WHERE conversation_id=%s AND employee_id=%s""",
                (title, Jsonb(pending), Jsonb(response.get("citations", [])), conversation_id, employee_id))


def tickets(employee_id: str) -> list[dict]:
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT ticket_id,subject,description,status,created_at,resolved_at
            FROM tickets WHERE employee_id=%s ORDER BY created_at DESC LIMIT 100""", (employee_id,))
        rows = cur.fetchall()
    return [_row(row) for row in rows]


def ticket(employee_id: str, ticket_id: str) -> dict | None:
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT ticket_id,subject,description,status,created_at,resolved_at
            FROM tickets WHERE employee_id=%s AND ticket_id=%s""", (employee_id, ticket_id))
        row = cur.fetchone()
    return _row(row)
