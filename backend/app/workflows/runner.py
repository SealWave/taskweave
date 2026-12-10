"""Grant-gated published workflows with durable state and cancellation.

Electron exposes the desktop-only path. Browser execution remains internal.
"""

import json
import uuid
import time
import threading
from contextlib import contextmanager
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone

from app.db import memory_store
from app.workflows.browser_process import BrowserProcessSession, BrowserInterrupted
from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN
from app.workflows.local_task_board import LocalTaskBoardBrowserSession
from app.workflows.grants import authorize_step
from app.workflows.schema import WorkflowDocument, validate_graph
from app.workflows.store import get_revision
from app.workflows.verify import verify_browser_state


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_WORKER_LEASE_SECONDS = 90
_active_browser_sessions: dict[str, object] = {}
_active_browser_sessions_lock = threading.Lock()


def _make_browser_session(domain: str, browser_factory):
    if browser_factory is BrowserProcessSession and domain == LOCAL_TASK_BOARD_DOMAIN:
        return BrowserProcessSession(domain, factory=LocalTaskBoardBrowserSession)
    return browser_factory(domain)


@contextmanager
def _registered_browser_session(run_id: str, factory, domain):
    with factory(domain) as session:
        with _active_browser_sessions_lock:
            _active_browser_sessions[run_id] = session
        try:
            yield session
        finally:
            with _active_browser_sessions_lock:
                if _active_browser_sessions.get(run_id) is session:
                    _active_browser_sessions.pop(run_id, None)


def cancel_active_browser_session(run_id: str) -> bool:
    """Immediately terminate an active supervised browser process, if present."""
    with _active_browser_sessions_lock:
        session = _active_browser_sessions.get(run_id)
    if session is None:
        return False
    cancel = getattr(session, "cancel", None)
    if not callable(cancel):
        return False
    cancel()
    return True


def _lease_expiry() -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=_WORKER_LEASE_SECONDS)).isoformat()


def init_workflow_runs() -> None:
    conn = memory_store.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_runs (
            id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL,
            status TEXT NOT NULL,
            run_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(workflow_runs)")}
        if "cancel_requested" not in columns:
            conn.execute("ALTER TABLE workflow_runs ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
        if "lease_expires_at" not in columns:
            conn.execute("ALTER TABLE workflow_runs ADD COLUMN lease_expires_at TEXT")
        if "worker_claimed" not in columns:
            conn.execute("ALTER TABLE workflow_runs ADD COLUMN worker_claimed INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS workflow_runs_by_revision ON workflow_runs(revision_id, created_at)")
        _backfill_missing_workflow_leases(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS workflow_run_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            event_json TEXT NOT NULL,
            FOREIGN KEY(run_id) REFERENCES workflow_runs(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS workflow_run_events_by_run ON workflow_run_events(run_id, seq)")
        conn.commit()
    finally:
        conn.close()


def _backfill_missing_workflow_leases(conn) -> None:
    rows = conn.execute("""SELECT id, updated_at FROM workflow_runs
        WHERE status IN ('pending', 'running') AND lease_expires_at IS NULL""").fetchall()
    for run_id, updated_at in rows:
        try:
            base = datetime.fromisoformat(updated_at)
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            base = datetime.now(timezone.utc) - timedelta(seconds=_WORKER_LEASE_SECONDS)
        expiry = (base + timedelta(seconds=_WORKER_LEASE_SECONDS)).isoformat()
        conn.execute("UPDATE workflow_runs SET lease_expires_at = ? WHERE id = ? AND lease_expires_at IS NULL",
                     (expiry, run_id))


_TRANSITIONS = {
    "pending": {"pending", "running", "blocked", "cancelled", "failed"},
    "running": {"running", "completed", "blocked", "cancelled", "failed", "unknown_outcome"},
}


def _save_run(run: dict, recorded: dict | None = None) -> None:
    """Commit one event and its status snapshot together; never revive terminal runs."""
    candidate = {**run, "events": list(run["events"]), "updated_at": _now()}
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute("SELECT status, run_json, cancel_requested FROM workflow_runs WHERE id = ?",
                                (run["id"],)).fetchone()
        if previous is not None:
            candidate["events"] = json.loads(previous[1])["events"]
            if previous[2] and candidate["status"] == "completed":
                candidate["status"] = "cancelled"
                recorded = {"type": "cancelled", "step_id": None,
                            "at": _now(), "reason": "user_requested"}
            if candidate["status"] not in _TRANSITIONS.get(previous[0], set()):
                raise ValueError("Invalid workflow run state transition")
        elif candidate["status"] != "pending":
            raise ValueError("New workflow runs must start pending")
        if recorded is not None:
            candidate["events"].append(recorded)
        # Every durable progress event renews the worker lease. A terminal state
        # clears it so recovery never revisits an already settled run.
        candidate["lease_expires_at"] = (_lease_expiry()
                                         if candidate["status"] in {"pending", "running"} else None)
        conn.execute("""INSERT INTO workflow_runs
            (id, revision_id, status, run_json, created_at, updated_at, lease_expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET status=excluded.status,
                run_json=excluded.run_json, updated_at=excluded.updated_at,
                lease_expires_at=excluded.lease_expires_at""",
            (candidate["id"], candidate["revision_id"], candidate["status"],
             json.dumps(candidate, separators=(",", ":"), allow_nan=False),
             candidate["created_at"], candidate["updated_at"], candidate["lease_expires_at"]))
        if recorded is not None:
            conn.execute("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                         (run["id"], json.dumps(recorded, separators=(",", ":"), allow_nan=False)))
        conn.commit()
        run.update(candidate)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_workflow_run(run_id: str) -> dict | None:
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN")
        row = conn.execute("SELECT run_json, cancel_requested, lease_expires_at FROM workflow_runs WHERE id = ?",
                           (run_id,)).fetchone()
        event_rows = conn.execute("""SELECT event_json FROM workflow_run_events
            WHERE run_id = ? ORDER BY seq""", (run_id,)).fetchall()
    finally:
        conn.close()
    if row is None:
        return None
    run = json.loads(row[0])
    run["cancel_requested"] = bool(row[1])
    run["lease_expires_at"] = row[2]
    if event_rows:
        run["events"] = [json.loads(event_row[0]) for event_row in event_rows]
    return run


def list_active_workflow_runs() -> list[dict]:
    conn = memory_store.get_connection()
    try:
        rows = conn.execute("SELECT id FROM workflow_runs WHERE status IN ('pending','running')").fetchall()
    finally:
        conn.close()
    return [run for (run_id,) in rows if (run := get_workflow_run(run_id)) is not None]


def prepare_workflow_run(revision_id: str, *, desktop_grant_ids: dict[str, str] | None = None,
                         browser_grant_ids: dict[str, str] | None = None) -> dict:
    """Persist a pending run before dispatch so clients can stop or observe it."""
    if get_revision(revision_id) is None:
        raise KeyError("Workflow revision not found")
    timestamp = _now()
    run = {"id": str(uuid.uuid4()), "revision_id": revision_id, "status": "pending",
           "events": [], "created_at": timestamp, "updated_at": timestamp,
           "desktop_grant_ids": dict(desktop_grant_ids or {}),
           "browser_grant_ids": dict(browser_grant_ids or {})}
    _save_run(run, {"type": "pending", "step_id": None, "at": timestamp})
    return run


def request_cancel_workflow_run(run_id: str) -> bool:
    """Persist cancellation and its audit event; the supervisor polls this flag."""
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status, run_json, cancel_requested, worker_claimed FROM workflow_runs WHERE id = ?",
                           (run_id,)).fetchone()
        if row is None or row[0] not in {"pending", "running"}:
            return False
        if row[2]:
            return True
        run = json.loads(row[1])
        recorded = {"type": "cancel_requested", "step_id": None, "at": _now()}
        run["events"].append(recorded)
        run["updated_at"] = recorded["at"]
        terminal = row[0] == "pending" and not row[3]
        if terminal:
            run["status"] = "cancelled"
            cancelled = {"type": "cancelled", "step_id": None, "at": _now(), "reason": "user_requested"}
            run["events"].append(cancelled)
            run["updated_at"] = cancelled["at"]
        conn.execute("""UPDATE workflow_runs SET cancel_requested = 1, status = ?, run_json = ?, updated_at = ?,
            lease_expires_at = CASE WHEN ? THEN NULL ELSE lease_expires_at END
            WHERE id = ?""", ("cancelled" if terminal else row[0], json.dumps(run, allow_nan=False),
                                run["updated_at"], int(terminal), run_id))
        conn.execute("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                     (run_id, json.dumps(recorded)))
        if terminal:
            conn.execute("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                         (run_id, json.dumps(cancelled)))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _claim_typed_run(run_id: str, revision_id: str, desktop_grants: dict[str, str],
                     browser_grants: dict[str, str]) -> dict:
    """Only one worker may consume a queued run, with its original grant set."""
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT revision_id, status, run_json, worker_claimed FROM workflow_runs WHERE id = ?",
                           (run_id,)).fetchone()
        if (row is None or row[0] != revision_id or row[1] != "pending" or row[3]):
            raise ValueError("Workflow run is unavailable or already claimed")
        run = json.loads(row[2])
        if (run.get("desktop_grant_ids", {}) != desktop_grants or
                run.get("browser_grant_ids", {}) != browser_grants):
            raise ValueError("Workflow dispatch grants do not match prepared run")
        conn.execute("""UPDATE workflow_runs
            SET worker_claimed = 1, status = 'running', updated_at = ?, lease_expires_at = ?
            WHERE id = ?""", (_now(), _lease_expiry(), run_id))
        conn.commit()
        return run
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _wait_for_desktop_verification(broker, child_run_id: str, run_id: str,
                                   timeout_seconds: int) -> dict:
    # A launch may return before the application process becomes observable.
    # Keep startup observation bounded below the worker lease and poll Stop.
    deadline = time.monotonic() + min(timeout_seconds, 30)
    while True:
        if _is_cancel_requested(run_id):
            raise BrowserInterrupted("user_requested")
        result = broker.verify_application(child_run_id)
        if result.get("status") == "verified":
            return result
        if result.get("status") != "verification_failed" or time.monotonic() >= deadline:
            return result
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))


def _is_cancel_requested(run_id: str) -> bool:
    conn = memory_store.get_connection()
    try:
        row = conn.execute("SELECT cancel_requested FROM workflow_runs WHERE id = ?",
                           (run_id,)).fetchone()
    finally:
        conn.close()
    return bool(row and row[0])


def recover_expired_workflow_runs(now: str | None = None) -> list[str]:
    """Close runs whose worker lease has definitely expired; never infer death early."""
    cutoff = now or _now()
    conn = memory_store.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("""SELECT id, status, run_json, cancel_requested, worker_claimed
            FROM workflow_runs
            WHERE status IN ('pending', 'running') AND lease_expires_at IS NOT NULL
              AND lease_expires_at <= ?""",
                            (cutoff,)).fetchall()
        recovered = []
        for run_id, status, encoded, cancel_requested, worker_claimed in rows:
            run = json.loads(encoded)
            if status == "pending" and not worker_claimed:
                final_status = "cancelled" if cancel_requested else "failed"
                reason = "worker_never_started"
            else:
                events = run.get("events", [])
                last_verified = max((index for index, item in enumerate(events)
                                     if item.get("type") == "verified"), default=-1)
                uncertain_write = any(item.get("type") in {"action_started", "action_executed"}
                                      and item.get("operation") in {"click", "fill", "launch_application",
                                                                     "navigate", "type", "press"}
                                      and index > last_verified
                                      for index, item in enumerate(events))
                final_status = ("unknown_outcome" if uncertain_write else
                                "cancelled" if cancel_requested else "failed")
                reason = "worker_lease_expired"

            timestamp = _now()
            event = {"type": final_status, "step_id": None, "at": timestamp, "reason": reason}
            previous_events = list(run.get("events", []))
            run["status"] = final_status
            run["updated_at"] = timestamp
            run["events"] = previous_events + [event]
            cursor = conn.execute("""UPDATE workflow_runs
                SET status = ?, run_json = ?, updated_at = ?, lease_expires_at = NULL
                WHERE id = ? AND status IN ('pending', 'running') AND lease_expires_at <= ?""",
                                 (final_status, json.dumps(run, separators=(",", ":"), allow_nan=False),
                                  timestamp, run_id, cutoff))
            if cursor.rowcount == 1:
                event_count = conn.execute("SELECT COUNT(*) FROM workflow_run_events WHERE run_id = ?",
                                           (run_id,)).fetchone()[0]
                if event_count == 0:
                    conn.executemany("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                                     [(run_id, json.dumps(item, separators=(",", ":"), allow_nan=False))
                                      for item in previous_events])
                conn.execute("INSERT INTO workflow_run_events (run_id, event_json) VALUES (?, ?)",
                             (run_id, json.dumps(event, separators=(",", ":"), allow_nan=False)))
                recovered.append(run_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return recovered


def _ordered_steps(document: WorkflowDocument) -> list:
    by_id = {step.id: step for step in document.steps}
    ordered, seen = [], set()

    def add(step_id: str) -> None:
        if step_id in seen:
            return
        for dependency in by_id[step_id].depends_on:
            add(dependency)
        seen.add(step_id)
        ordered.append(by_id[step_id])

    for step in document.steps:
        add(step.id)
    return ordered


def run_published_browser_workflow(revision_id: str, grant_ids: dict[str, str],
                                   browser_factory=BrowserProcessSession) -> dict:
    revision = get_revision(revision_id)
    if revision is None:
        raise KeyError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    validate_graph(document)
    steps = _ordered_steps(document)
    timestamp = _now()
    run = {"id": str(uuid.uuid4()), "revision_id": revision_id, "status": "pending",
           "events": [], "created_at": timestamp, "updated_at": timestamp}

    def event(kind: str, step_id: str | None = None, **details) -> None:
        recorded = {"type": kind, "step_id": step_id, "at": _now(), **details}
        _save_run(run, recorded)

    def stop(status: str, reason: str, step_id: str | None = None) -> dict:
        run["status"] = status
        event(status, step_id, reason=reason)
        return run

    event("pending")
    if any(step.kind not in {"browser_action", "verification"} for step in steps):
        return stop("blocked", "unsupported_step_kind")
    actions = [step for step in steps if step.kind == "browser_action"]
    if not actions:
        return stop("blocked", "no_browser_actions")
    domains = {step.browser_action.domain for step in actions}
    if len(domains) != 1:
        return stop("blocked", "multiple_domains")
    # Preflight every grant before any browser process or site can be contacted.
    for step in actions:
        grant_id = grant_ids.get(step.id)
        if not grant_id:
            return stop("blocked", "missing_grant", step.id)
        try:
            authorize_step(revision_id, step.id, grant_id)
        except ValueError:
            return stop("blocked", "invalid_grant", step.id)

    run["status"] = "running"
    event("running")
    pending_verifiers: set[str] = set()
    current_step = None
    unverified_write = False
    try:
        session = _make_browser_session(next(iter(domains)), browser_factory)
        if hasattr(session, "set_cancel_check"):
            session.set_cancel_check(lambda: _is_cancel_requested(run["id"]))
        if _is_cancel_requested(run["id"]):
            return stop("cancelled", "user_requested")
        with _registered_browser_session(run["id"], lambda _domain: session,
                                         next(iter(domains))) as browser:
            for step in steps:
                current_step = step.id
                if _is_cancel_requested(run["id"]):
                    return stop("unknown_outcome" if unverified_write else "cancelled",
                                "user_requested", step.id)
                if step.kind == "browser_action":
                    if pending_verifiers:
                        return stop("blocked", "prior_action_unverified", step.id)
                    # Recheck immediately before use in case of expiry or revocation.
                    try:
                        authorize_step(revision_id, step.id, grant_ids[step.id])
                    except ValueError:
                        return stop("blocked", "invalid_grant", step.id)
                    event("action_started", step.id, operation=step.browser_action.operation)
                    unverified_write = step.browser_action.operation in {"click", "fill", "scroll"}
                    browser.execute(step.browser_action, timeout_seconds=step.timeout_seconds)
                    event("action_executed", step.id, operation=step.browser_action.operation)
                    pending_verifiers.add(step.verifier_step_id)
                else:
                    result = (browser.verify(step.verification, step.timeout_seconds)
                              if hasattr(browser, "verify") else
                              verify_browser_state(browser.page, step.verification))
                    if not result["passed"]:
                        return stop("failed", "verification_failed", step.id)
                    pending_verifiers.discard(step.id)
                    if not pending_verifiers:
                        unverified_write = False
                    event("verified", step.id, operation=step.verification.operation)
        if pending_verifiers:
            return stop("failed", "verification_missing")
        if _is_cancel_requested(run["id"]):
            return stop("cancelled", "user_requested")
        run["status"] = "completed"
        event("completed")
        return run
    except BrowserInterrupted:
        return stop("unknown_outcome" if unverified_write else "cancelled",
                    "user_requested", current_step)
    except Exception as exc:
        # Browser errors can contain page data; persist only the exception class.
        return stop("unknown_outcome" if unverified_write else "failed",
                    f"execution_error:{type(exc).__name__}", current_step)


def run_published_typed_workflow(
    revision_id: str,
    desktop_grant_ids: dict[str, str],
    browser_grant_ids: dict[str, str],
    *,
    desktop_broker=None,
    browser_factory=BrowserProcessSession,
    prepared_run_id: str | None = None,
) -> dict:
    """Run one immutable desktop/browser workflow without generated code.

    Every action grant is preflighted before the first side effect and checked
    again immediately before use. Each action must be followed by its declared
    independent verifier.
    """
    from app.desktop.grants import authorize_persisted_desktop_action
    if desktop_broker is None:
        from app.desktop.routes import desktop_broker as trusted_broker
        desktop_broker = trusted_broker

    revision = get_revision(revision_id)
    if revision is None:
        raise KeyError("Workflow revision not found")
    document = WorkflowDocument.model_validate(revision["document"])
    validate_graph(document)
    steps = _ordered_steps(document)
    if prepared_run_id is None:
        run = prepare_workflow_run(revision_id, desktop_grant_ids=desktop_grant_ids,
                                   browser_grant_ids=browser_grant_ids)
        prepared_run_id = run["id"]
    prepared = get_workflow_run(prepared_run_id)
    if prepared is not None and prepared.get("cancel_requested") and prepared["status"] == "cancelled":
        return prepared
    run = _claim_typed_run(prepared_run_id, revision_id, desktop_grant_ids, browser_grant_ids)

    def event(kind: str, step_id: str | None = None, **details) -> None:
        _save_run(run, {"type": kind, "step_id": step_id, "at": _now(), **details})

    def stop(status: str, reason: str, step_id: str | None = None) -> dict:
        run["status"] = status
        event(status, step_id, reason=reason)
        return run

    allowed = {"desktop_action", "desktop_verification", "browser_action", "verification"}
    if any(step.kind not in allowed for step in steps):
        return stop("blocked", "unsupported_step_kind")
    if _is_cancel_requested(run["id"]):
        return stop("cancelled", "user_requested")
    desktop_actions = [step for step in steps if step.kind == "desktop_action"]
    browser_actions = [step for step in steps if step.kind == "browser_action"]
    if not desktop_actions and not browser_actions:
        return stop("blocked", "no_typed_actions")
    domains = {step.browser_action.domain for step in browser_actions}
    if len(domains) > 1:
        return stop("blocked", "multiple_domains")

    # Preflight the complete authority set before launching an app or browser.
    for step in desktop_actions:
        grant_id = desktop_grant_ids.get(step.id)
        if not grant_id:
            return stop("blocked", "missing_desktop_grant", step.id)
        try:
            authorize_persisted_desktop_action(
                revision_id, step.desktop_action, grant_id)
        except ValueError:
            return stop("blocked", "invalid_desktop_grant", step.id)
    for step in browser_actions:
        grant_id = browser_grant_ids.get(step.id)
        if not grant_id:
            return stop("blocked", "missing_browser_grant", step.id)
        try:
            authorize_step(revision_id, step.id, grant_id)
        except ValueError:
            return stop("blocked", "invalid_browser_grant", step.id)

    run["status"] = "running"
    event("running")
    pending_verifiers: set[str] = set()
    desktop_verifier_runs: dict[str, str] = {}
    desktop_screenshot_images: dict[str, bytes] = {}
    browser = None
    current_step = None
    unverified_effect = False
    try:
        with ExitStack() as resources:
            for step in steps:
                current_step = step.id
                if _is_cancel_requested(run["id"]):
                    for child_run_id in desktop_verifier_runs.values():
                        try:
                            desktop_broker.cancel(child_run_id)
                        except Exception:
                            pass
                    return stop("unknown_outcome" if unverified_effect else "cancelled",
                                "user_requested", step.id)
                screenshot_support = (
                    step.kind == "desktop_action"
                    and step.desktop_action.operation == "take_screenshot"
                    and any(
                        (verification := next((candidate for candidate in steps
                                               if candidate.id == verifier_id), None)) is not None
                        and verification.kind == "desktop_verification"
                        and verification.desktop_verification.operation in {"screen_scrolled", "screen_changed"}
                        and verification.desktop_verification.after_screenshot_step_id == step.id
                        for verifier_id in pending_verifiers
                    )
                )
                if pending_verifiers and step.id not in pending_verifiers and not screenshot_support:
                    return stop("blocked", "prior_action_unverified", step.id)
                if step.kind == "desktop_action":
                    grant_id = desktop_grant_ids[step.id]
                    try:
                        authorize_persisted_desktop_action(
                            revision_id, step.desktop_action, grant_id)
                    except ValueError:
                        return stop("blocked", "invalid_desktop_grant", step.id)
                    event("action_started", step.id, operation=step.desktop_action.operation,
                          surface="desktop")
                    result = desktop_broker.execute(
                        revision_id, step.desktop_action, grant_id,
                        target_window_title=step.target_window_title,
                    )
                    if step.desktop_action.operation == "take_screenshot":
                        desktop_screenshot_images[step.id] = desktop_broker.consume_screenshot(
                            revision_id, result["run_id"], grant_id)
                        if (document.desktop_outcome and
                                step.id == document.desktop_outcome.baseline_screenshot_step_id):
                            from app.desktop.screen_verification import verify_screen_text_absent
                            baseline = verify_screen_text_absent(
                                desktop_screenshot_images.pop(step.id), document.desktop_outcome)
                            event("baseline_outcome_check", evidence=baseline)
                            if not baseline["passed"]:
                                return stop("failed", baseline["reason"])
                    else:
                        desktop_verifier_runs[step.verifier_step_id] = result["run_id"]
                        pending_verifiers.add(step.verifier_step_id)
                        unverified_effect = True
                    event("action_executed", step.id, operation=step.desktop_action.operation,
                          surface="desktop", child_run_id=result["run_id"])
                elif step.kind == "desktop_verification":
                    operation = step.desktop_verification.operation
                    if operation == "screen_geometry_matches":
                        screenshot_id = step.desktop_verification.screenshot_step_id
                        screenshot_image = desktop_screenshot_images.get(screenshot_id)
                        from app.desktop.screen_verification import verify_screen_geometry
                        result = (verify_screen_geometry(
                            screenshot_image, step.desktop_verification.expected_width,
                            step.desktop_verification.expected_height)
                            if screenshot_image is not None else
                            {"passed": False, "operation": operation,
                             "reason": "screenshot_evidence_missing"})
                        child_run_id = None
                        verified = result.get("passed") is True
                    else:
                        child_run_id = desktop_verifier_runs.get(step.id)
                        if child_run_id is None:
                            return stop("failed", "verification_missing", step.id)
                    if operation == "screen_scrolled":
                        before_id = step.desktop_verification.before_screenshot_step_id
                        after_id = step.desktop_verification.after_screenshot_step_id
                        before_image = desktop_screenshot_images.pop(before_id, None)
                        after_image = desktop_screenshot_images.pop(after_id, None)
                        from app.desktop.screen_verification import verify_screen_scroll
                        result = (verify_screen_scroll(before_image, after_image,
                                                       step.desktop_verification.direction)
                                  if before_image is not None and after_image is not None else
                                  {"passed": False, "reason": "screenshot_evidence_missing"})
                        verified = result.get("passed") is True
                    elif operation == "screen_changed":
                        before_id = step.desktop_verification.before_screenshot_step_id
                        after_id = step.desktop_verification.after_screenshot_step_id
                        before_image = desktop_screenshot_images.pop(before_id, None)
                        after_image = desktop_screenshot_images.pop(after_id, None)
                        from app.desktop.screen_verification import verify_screen_changed
                        result = (verify_screen_changed(before_image, after_image)
                                  if before_image is not None and after_image is not None else
                                  {"passed": False, "reason": "screenshot_evidence_missing"})
                        verified = result.get("passed") is True
                    elif operation != "screen_geometry_matches":
                        result = _wait_for_desktop_verification(
                            desktop_broker, child_run_id, run["id"], step.timeout_seconds)
                        verified = result.get("status") == "verified"
                    if not verified:
                        if child_run_id is not None:
                            try:
                                desktop_broker.cancel(child_run_id)
                            except Exception:
                                pass
                        return stop("failed", "verification_failed", step.id)
                    pending_verifiers.discard(step.id)
                    desktop_verifier_runs.pop(step.id, None)
                    unverified_effect = False
                    event("verified", step.id, operation=step.desktop_verification.operation,
                          surface="desktop", child_run_id=child_run_id,
                          **({"evidence": {key: value for key, value in result.items()
                                           if key not in {"passed", "reason"}}}
                             if operation in {"screen_scrolled", "screen_geometry_matches", "screen_changed"} else {}))
                elif step.kind == "browser_action":
                    if browser is None:
                        browser = resources.enter_context(
                            _registered_browser_session(
                                run["id"],
                                lambda domain: _make_browser_session(domain, browser_factory),
                                next(iter(domains)))
                        )
                        if hasattr(browser, "set_cancel_check"):
                            browser.set_cancel_check(lambda: _is_cancel_requested(run["id"]))
                    try:
                        authorize_step(revision_id, step.id, browser_grant_ids[step.id])
                    except ValueError:
                        return stop("blocked", "invalid_browser_grant", step.id)
                    event("action_started", step.id, operation=step.browser_action.operation,
                          surface="browser")
                    unverified_effect = step.browser_action.operation in {
                        "navigate", "click", "fill", "scroll",
                    }
                    browser.execute(step.browser_action, timeout_seconds=step.timeout_seconds)
                    pending_verifiers.add(step.verifier_step_id)
                    event("action_executed", step.id, operation=step.browser_action.operation,
                          surface="browser")
                else:
                    if browser is None:
                        return stop("failed", "verification_missing", step.id)
                    result = (browser.verify(step.verification, step.timeout_seconds)
                              if hasattr(browser, "verify") else
                              verify_browser_state(browser.page, step.verification))
                    if not result["passed"]:
                        return stop("failed", "verification_failed", step.id)
                    pending_verifiers.discard(step.id)
                    unverified_effect = False
                    event("verified", step.id, operation=step.verification.operation,
                          surface="browser")
        if pending_verifiers:
            return stop("failed", "verification_missing")
        if _is_cancel_requested(run["id"]):
            return stop("cancelled", "user_requested")
        if document.desktop_outcome:
            from app.desktop.screen_verification import verify_screen_text
            outcome = verify_screen_text(
                desktop_screenshot_images.pop(document.desktop_outcome.screenshot_step_id, b""),
                document.desktop_outcome)
            event("outcome_verification", evidence=outcome)
            if not outcome["passed"]:
                return stop("unknown_outcome", outcome["reason"])
            run["status"] = "verified"
            event("verified", operation="screen_text_present")
        else:
            run["status"] = "completed"
            event("completed")
        return run
    except BrowserInterrupted:
        for child_run_id in desktop_verifier_runs.values():
            try:
                desktop_broker.cancel(child_run_id)
            except Exception:
                pass
        return stop("unknown_outcome" if unverified_effect else "cancelled",
                    "user_requested", current_step)
    except Exception as exc:
        if _is_cancel_requested(run["id"]):
            for child_run_id in desktop_verifier_runs.values():
                try:
                    desktop_broker.cancel(child_run_id)
                except Exception:
                    pass
            return stop("unknown_outcome" if unverified_effect else "cancelled",
                        "user_requested", current_step)
        return stop("unknown_outcome" if unverified_effect else "failed",
                    f"execution_error:{type(exc).__name__}", current_step)
