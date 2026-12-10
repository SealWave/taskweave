"""Safe, recoverable filesystem operations for OpenAdapt capture sessions."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import threading
import uuid

from app.db.memory_store import get_connection


class CaptureNotFound(Exception):
    pass


class CaptureConflict(Exception):
    pass


_locks_guard = threading.Lock()
_session_locks: dict[str, threading.Lock] = {}


def capture_root() -> Path:
    return (Path.home() / ".openadapt" / "captures").resolve()


def trash_root() -> Path:
    return (Path.home() / ".pcos" / "trash" / "captures").resolve()


def init_capture_trash() -> None:
    conn = get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS capture_trash (
            id TEXT PRIMARY KEY,
            capture_id TEXT NOT NULL UNIQUE,
            session_id TEXT NOT NULL,
            moved_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS capture_trash_by_session ON capture_trash(session_id)")
        conn.commit()
    finally:
        conn.close()


def safe_session_dir(session_id: str) -> Path:
    if not session_id or "\x00" in session_id:
        raise ValueError("Capture session id is invalid")
    root = capture_root()
    relative = Path(session_id)
    if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
        raise ValueError("Capture session id must be root-relative")
    candidate = (root / relative).resolve()
    if candidate == root or not candidate.is_relative_to(root):
        raise ValueError("Capture session path escapes the capture directory")
    return candidate


def capture_id_for_session(session_id: str) -> str:
    normalized = Path(session_id).as_posix()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


def session_operation(session_id: str):
    """Return a context manager that exclusively owns one session operation."""
    with _locks_guard:
        lock = _session_locks.setdefault(session_id, threading.Lock())

    @contextmanager
    def owned_operation():
        if not lock.acquire(blocking=False):
            raise CaptureConflict("Capture session is already being processed")
        try:
            yield
        finally:
            lock.release()

    return owned_operation()


def _recording_owns(session_dir: Path) -> bool:
    state_path = Path.home() / ".pcos" / "recording_state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        pid = state.get("pid")
        active_dir = Path(state.get("capture_dir", "")).resolve()
        if active_dir != session_dir or not pid:
            return False
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def is_recording_session(session_id: str) -> bool:
    """True only while the trusted local recorder process still owns this session."""
    try:
        return _recording_owns(safe_session_dir(session_id))
    except (ValueError, OSError):
        return False


def _find_session_dir(capture_id: str) -> tuple[str, Path]:
    if not capture_id or len(capture_id) != 32 or any(c not in "0123456789abcdef" for c in capture_id):
        raise ValueError("Capture id is invalid")
    root = capture_root()
    for database in root.glob("**/recording.db"):
        try:
            session_dir = database.parent.resolve()
            if not session_dir.is_relative_to(root) or session_dir == root:
                continue
            session_id = session_dir.relative_to(root).as_posix()
            if capture_id_for_session(session_id) == capture_id:
                return session_id, session_dir
        except OSError:
            continue
    raise CaptureNotFound("Capture session not found")


def trash_capture(capture_id: str) -> dict:
    session_id, source = _find_session_dir(capture_id)
    with session_operation(session_id):
        if _recording_owns(source):
            raise CaptureConflict("Stop recording before moving this session to trash")
        trash_root().mkdir(parents=True, exist_ok=True)
        trash_id = str(uuid.uuid4())
        destination = trash_root() / trash_id
        try:
            os.replace(source, destination)
        except OSError as exc:
            raise CaptureConflict("Capture could not be moved safely; the original session was left in place") from exc

        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO capture_trash (id, capture_id, session_id, moved_at) VALUES (?, ?, ?, ?)",
                (trash_id, capture_id, session_id, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            os.replace(destination, source)
            raise
        finally:
            conn.close()
    return {"status": "trashed", "capture_id": capture_id, "trash_id": trash_id}


def restore_capture(trash_id: str) -> dict:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT capture_id, session_id FROM capture_trash WHERE id = ?", (trash_id,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise CaptureNotFound("Trashed capture not found")

    capture_id, session_id = row
    with session_operation(session_id):
        source = (trash_root() / trash_id).resolve()
        if source.parent != trash_root() or not source.is_dir():
            raise CaptureNotFound("Trashed capture files are missing")
        destination = safe_session_dir(session_id)
        if destination.exists():
            raise CaptureConflict("A capture already exists at the original location")
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(source, destination)
        except OSError as exc:
            raise CaptureConflict("Capture could not be restored safely") from exc

        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM capture_trash WHERE id = ?", (trash_id,))
            conn.commit()
        except Exception:
            conn.rollback()
            os.replace(destination, source)
            raise
        finally:
            conn.close()
    return {"status": "restored", "capture_id": capture_id}
