"""Local approval identities have revocable, expiring, hashed sessions."""

from datetime import datetime, timedelta, timezone

import pytest


def test_session_authenticates_only_its_active_identity(tmp_db):
    from app.auth.local_identity import (
        authenticate_session, create_local_identity, create_session,
        init_local_identity_tables, revoke_session,
    )

    init_local_identity_tables()
    identity = create_local_identity("Primary user")
    session, token = create_session(identity.id, ttl=timedelta(minutes=5))
    assert authenticate_session(token).id == identity.id
    revoke_session(session.id)
    with pytest.raises(ValueError, match="revoked"):
        authenticate_session(token)


def test_session_expiry_is_checked_against_injected_current_time(tmp_db):
    from app.auth.local_identity import (
        authenticate_session, create_local_identity, create_session,
        init_local_identity_tables,
    )

    init_local_identity_tables()
    identity = create_local_identity("Primary user")
    issued_at = datetime(2026, 10, 28, tzinfo=timezone.utc)
    _session, token = create_session(identity.id, ttl=timedelta(seconds=1), now=issued_at)
    with pytest.raises(ValueError, match="expired"):
        authenticate_session(token, now=issued_at + timedelta(seconds=1))


def test_session_token_is_not_persisted_in_plaintext(tmp_db):
    from app.db import memory_store
    from app.auth.local_identity import (
        create_local_identity, create_session, init_local_identity_tables,
    )

    init_local_identity_tables()
    identity = create_local_identity("Primary user")
    _session, token = create_session(identity.id)
    conn = memory_store.get_connection()
    try:
        serialized = " ".join(str(value) for row in conn.execute(
            "SELECT identity_id, token_sha256, expires_at FROM local_sessions").fetchall() for value in row)
    finally:
        conn.close()
    assert token not in serialized
