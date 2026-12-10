"""
Pipeline data models — canonical representations of recorded task sessions.
"""
from dataclasses import dataclass, field
from typing import Optional
import uuid


@dataclass
class CaptureScreenGeometry:
    """Versioned coordinate frame captured with one OpenAdapt monitor recording."""
    schema_version: int = 1
    width: int = 0
    height: int = 0
    pixel_ratio: float = 1.0
    coordinate_space: str = "monitor_pixels"

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "width": self.width,
            "height": self.height,
            "pixel_ratio": self.pixel_ratio,
            "coordinate_space": self.coordinate_space,
        }

    @classmethod
    def from_dict(cls, value: dict) -> "CaptureScreenGeometry":
        return cls(**{key: value[key] for key in cls.__dataclass_fields__ if key in value})


@dataclass
class CaptureWindowGeometry:
    """Window bounds recorded in the same monitor-pixel frame as an action."""
    schema_version: int = 1
    coordinate_space: str = "monitor_pixels"
    title: str = ""
    left: float = 0.0
    top: float = 0.0
    width: float = 0.0
    height: float = 0.0

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "coordinate_space": self.coordinate_space,
            "title": self.title,
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }

    @classmethod
    def from_dict(cls, value: dict) -> "CaptureWindowGeometry":
        return cls(**{key: value[key] for key in cls.__dataclass_fields__ if key in value})


@dataclass
class PipelineStep:
    """An atomic action within a subtask."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = 0.0
    action_type: str = ""        # "click" | "type" | "navigate" | "scroll" | "read" | "wait"
    target: str = ""             # window title or element description
    value: Optional[str] = None  # typed text, URL navigated to, etc.
    screenshot_ref: Optional[str] = None
    inferred_purpose: str = ""   # LLM annotation of what this step accomplished
    scroll_dx: Optional[float] = None
    scroll_dy: Optional[float] = None
    mouse_x: Optional[float] = None
    mouse_y: Optional[float] = None
    mouse_end_x: Optional[float] = None
    mouse_end_y: Optional[float] = None
    mouse_button: Optional[str] = None
    duration_ms: Optional[int] = None
    target_window_title: Optional[str] = None
    target_window_geometry: Optional[CaptureWindowGeometry] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "action_type": self.action_type,
            "target": self.target,
            "value": self.value,
            "screenshot_ref": self.screenshot_ref,
            "inferred_purpose": self.inferred_purpose,
            "scroll_dx": self.scroll_dx,
            "scroll_dy": self.scroll_dy,
            "mouse_x": self.mouse_x,
            "mouse_y": self.mouse_y,
            "mouse_end_x": self.mouse_end_x,
            "mouse_end_y": self.mouse_end_y,
            "mouse_button": self.mouse_button,
            "duration_ms": self.duration_ms,
            "target_window_title": self.target_window_title,
            "target_window_geometry": (self.target_window_geometry.to_dict()
                                       if self.target_window_geometry else None),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PipelineStep":
        values = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        geometry = values.get("target_window_geometry")
        if isinstance(geometry, dict):
            values["target_window_geometry"] = CaptureWindowGeometry.from_dict(geometry)
        return cls(**values)


@dataclass
class PipelineSubtask:
    """A logical group of steps that accomplish one sub-goal."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    steps: list = field(default_factory=list)  # list[PipelineStep]
    estimated_duration_s: float = 0.0
    is_deterministic: bool = True    # can be replayed with fixed inputs
    requires_llm: bool = False       # needs local LLM during execution
    requires_web_agent: bool = False # needs browser-use

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "estimated_duration_s": self.estimated_duration_s,
            "is_deterministic": self.is_deterministic,
            "requires_llm": self.requires_llm,
            "requires_web_agent": self.requires_web_agent,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PipelineSubtask":
        steps = [PipelineStep.from_dict(s) for s in d.get("steps", [])]
        obj = cls(
            id=d.get("id", str(uuid.uuid4())),
            name=d.get("name", ""),
            description=d.get("description", ""),
            steps=steps,
            estimated_duration_s=d.get("estimated_duration_s", 0.0),
            is_deterministic=d.get("is_deterministic", True),
            requires_llm=d.get("requires_llm", False),
            requires_web_agent=d.get("requires_web_agent", False),
        )
        return obj


@dataclass
class Pipeline:
    """
    Top-level structured representation of a recorded user session.
    Produced by Sub-System 1 (Pipeline Ingestion & Inference).
    Consumed by Sub-System 2 (Agent Orchestration Layer).
    """
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str = ""
    source_db_path: str = ""
    created_at: str = ""
    main_task: str = ""
    main_intent: str = ""
    source_task_description: str = ""
    confidence: float = 0.0
    subtasks: list = field(default_factory=list)  # list[PipelineSubtask]
    raw_event_count: int = 0
    duration_s: float = 0.0
    status: str = "raw"   # raw | segmented | inferred | ready
    screen_geometry: Optional[CaptureScreenGeometry] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "source_db_path": self.source_db_path,
            "created_at": self.created_at,
            "main_task": self.main_task,
            "main_intent": self.main_intent,
            "source_task_description": self.source_task_description,
            "confidence": self.confidence,
            "subtasks": [st.to_dict() for st in self.subtasks],
            "raw_event_count": self.raw_event_count,
            "duration_s": self.duration_s,
            "status": self.status,
            "screen_geometry": self.screen_geometry.to_dict() if self.screen_geometry else None,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Pipeline":
        subtasks = [PipelineSubtask.from_dict(st) for st in d.get("subtasks", [])]
        obj = cls(
            id=d.get("id", str(uuid.uuid4())),
            session_id=d.get("session_id", ""),
            source_db_path=d.get("source_db_path", ""),
            created_at=d.get("created_at", ""),
            main_task=d.get("main_task", ""),
            main_intent=d.get("main_intent", ""),
            source_task_description=d.get("source_task_description", ""),
            confidence=d.get("confidence", 0.0),
            subtasks=subtasks,
            raw_event_count=d.get("raw_event_count", 0),
            duration_s=d.get("duration_s", 0.0),
            status=d.get("status", "raw"),
            screen_geometry=(CaptureScreenGeometry.from_dict(d["screen_geometry"])
                             if isinstance(d.get("screen_geometry"), dict) else None),
        )
        return obj
