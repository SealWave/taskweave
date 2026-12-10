"""Persistent local identities and revocable opaque sessions.

This module intentionally has no HTTP session-minting route. The caller must
eventually be an Electron/OS-backed bootstrap that proves user authority.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import uuid

from app.db import memory_store


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone")
    return value.astimezone(timezone.utc).isoformat()


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Stored timestamp has no timezone")
    return parsed.astimezone(timezone.utc)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LocalIdentity:
    id: str
    display_name: str
    created_at: datetime


@dataclass(frozen=True)
class LocalSession:
    id: str
    identity_id: str
    expires_at: datetime
    created_at: datetime


def init_local_identity_tables() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS local_identities (
            id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS local_sessions (
            id TEXT PRIMARY KEY,
            identity_id TEXT NOT NULL,
            token_sha256 TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            FOREIGN KEY(identity_id) REFERENCES local_identities(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS local_sessions_by_identity ON local_sessions(identity_id)")
        conn.commit()
    finally:
        conn.close()


def create_local_identity(display_name: str, now: datetime | None = None) -> LocalIdentity:
    if not display_name or len(display_name) > 100:
        raise ValueError("Identity display name must be 1-100 characters")
    created_at = now or _utc_now()
    identity = LocalIdentity(str(uuid.uuid4()), display_name, created_at)
    conn = memory_store.get_connection()
    try:
        conn.execute("INSERT INTO local_identities (id, display_name, created_at) VALUES (?, ?, ?)",
                     (identity.id, identity.display_name, _timestamp(identity.created_at)))
        conn.commit()
    finally:
        conn.close()
    return identity


def get_or_create_local_identity(display_name: str) -> LocalIdentity:
    """Return a stable local owner identity for the trusted desktop shell."""
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT id, display_name, created_at FROM local_identities WHERE display_name = ?",
                           (display_name,)).fetchone()
    finally:
        conn.close()
    if row is not None:
        return LocalIdentity(row[0], row[1], _parse_timestamp(row[2]))
    return create_local_identity(display_name)


def create_session(identity_id: str, ttl: timedelta = timedelta(hours=8),
                   now: datetime | None = None) -> tuple[LocalSession, str]:
    if ttl.total_seconds() <= 0:
        raise ValueError("Session lifetime must be positive")
    created_at = now or _utc_now()
    expires_at = created_at + ttl
    session = LocalSession(str(uuid.uuid4()), identity_id, expires_at, created_at)
    token = secrets.token_urlsafe(32)
    conn = memory_store.get_connection()
    try:
        identity = conn.execute("SELECT id FROM local_identities WHERE id = ?", (identity_id,)).fetchone()
        if identity is None:
            raise ValueError("Local identity not found")
        conn.execute("""INSERT INTO local_sessions
            (id, identity_id, token_sha256, expires_at, created_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, NULL)""",
            (session.id, session.identity_id, _token_hash(token),
             _timestamp(session.expires_at), _timestamp(session.created_at)))
        conn.commit()
    finally:
        conn.close()
    return session, token


def authenticate_session(token: str, now: datetime | None = None) -> LocalIdentity:
    if not token:
        raise ValueError("Session token is required")
    conn = memory_store.get_connection()
    try:
        row = conn.execute("""SELECT i.id, i.display_name, i.created_at,
                s.expires_at, s.revoked_at
            FROM local_sessions s JOIN local_identities i ON i.id = s.identity_id
            WHERE s.token_sha256 = ?""", (_token_hash(token),)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError("Session is invalid")
    if row[4] is not None:
        raise ValueError("Session is revoked")
    if (now or _utc_now()) >= _parse_timestamp(row[3]):
        raise ValueError("Session is expired")
    return LocalIdentity(row[0], row[1], _parse_timestamp(row[2]))


def revoke_session(session_id: str, now: datetime | None = None) -> bool:
    revoked_at = now or _utc_now()
    conn = memory_store.get_connection()
    try:
        cursor = conn.execute("""UPDATE local_sessions SET revoked_at = ?
            WHERE id = ? AND revoked_at IS NULL""", (_timestamp(revoked_at), session_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()
