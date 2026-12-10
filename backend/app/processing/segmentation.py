from datetime import datetime, timezone

from app.ai.intent_inference import infer_intent
from app.db.memory_store import get_connection


class TaskSegmentation:
    def __init__(self):
        self.current_task_buffer = []
        self.last_app = None
        self.last_project = None
        self.idle_time_threshold_seconds = 300  # 5 minutes

    def process_world_state(self, world_state):
        """
        Examines the world state for task boundaries (cheap boundary detection).
        If a boundary is found, it triggers intent inference via LLM to label the completed task.
        """
        boundary_detected = False
        reason = ""

        current_app = world_state.get("active_application")
        current_project = world_state.get("current_project")

        if self.last_project and current_project and self.last_project != current_project:
            boundary_detected = True
            reason = "Project switch detected"

        self.last_app = current_app
        self.last_project = current_project

        # Stamp each world-state snapshot with a real ISO timestamp
        stamped = world_state.copy()
        stamped.setdefault("_captured_at", datetime.now(timezone.utc).isoformat())
        self.current_task_buffer.append(stamped)

        if boundary_detected:
            self._handle_boundary(reason)

    def _handle_boundary(self, reason):
        print(f"Task boundary detected: {reason}")
        if len(self.current_task_buffer) < 2:
            return  # Too short to be meaningful

        recent_events = [
            {"app": s.get("active_application"), "window": s.get("active_window_title")}
            for s in self.current_task_buffer[-10:]
        ]
        latest_state = self.current_task_buffer[-1]

        intent_result = infer_intent(recent_events, latest_state)

        # Pull real timestamps from the buffer snapshots
        start_time = self.current_task_buffer[0].get("_captured_at", datetime.now(timezone.utc).isoformat())
        end_time   = self.current_task_buffer[-1].get("_captured_at", datetime.now(timezone.utc).isoformat())

        self._save_task(intent_result, start_time, end_time)

        # Clear buffer for the next task
        self.current_task_buffer = []

    def _save_task(self, intent_result: dict, start_time: str, end_time: str) -> None:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO tasks (start_time, end_time, description, estimated_intent, confidence, status)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            start_time,
            end_time,
            intent_result.get("task", "Unknown"),
            intent_result.get("estimated_intent", ""),
            intent_result.get("confidence", 0.0),
            "completed",
        ))

        conn.commit()
        conn.close()
        print(f"Saved Task: {intent_result.get('task')}")
