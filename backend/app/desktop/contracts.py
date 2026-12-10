"""Strict data-only desktop action contract for the Linux/Wayland broker."""

import re
import uuid
import hashlib
import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


_KEY = re.compile(r"[a-z0-9_+-]{1,32}\Z", re.I)
DesktopCapability = Literal["launch_application", "screen_read", "mouse_input", "keyboard_input"]


class DesktopAction(BaseModel):
    """One approval-bound desktop operation; this is never executable code."""

    model_config = ConfigDict(extra="forbid", strict=True)

    operation: Literal[
        "launch_application", "take_screenshot", "mouse_move", "mouse_click",
        "mouse_drag", "mouse_scroll", "keyboard_type", "key_press", "hotkey",
    ]
    coordinate_space: Literal["screen_normalized", "window_normalized"] | None = None
    application: str | None = None
    x_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    y_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    end_x_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    end_y_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    duration_ms: int | None = Field(default=None, ge=1, le=3000)
    button: Literal["left", "middle", "right"] | None = None
    delta_x: float | None = Field(default=None, ge=-5000, le=5000)
    delta_y: float | None = Field(default=None, ge=-5000, le=5000)
    text: str | None = Field(default=None, min_length=1, max_length=4096)
    key: str | None = None
    keys: list[str] | None = Field(default=None, min_length=2, max_length=4)

    @model_validator(mode="after")
    def validate_operation_shape(self):
        pointer_operation = self.operation in {
            "mouse_move", "mouse_click", "mouse_drag", "mouse_scroll",
        }
        if self.coordinate_space == "window_normalized" and not pointer_operation:
            raise ValueError("Window-relative coordinates are only valid for pointer actions")
        if self.operation == "launch_application":
            if self.application != "firefox":
                raise ValueError("Only Firefox is currently an allowed desktop application")
            if any(value is not None for value in (self.x_ratio, self.y_ratio, self.end_x_ratio,
                                                    self.end_y_ratio, self.duration_ms, self.button,
                                                    self.delta_x, self.delta_y, self.text,
                                                    self.key, self.keys)):
                raise ValueError("Application launch accepts no additional fields")
        elif self.operation == "take_screenshot":
            if any(value is not None for value in (self.application, self.x_ratio, self.y_ratio,
                                                    self.end_x_ratio, self.end_y_ratio, self.duration_ms,
                                                    self.button, self.delta_x, self.delta_y,
                                                    self.text, self.key, self.keys)):
                raise ValueError("Screenshot accepts no additional fields")
        elif self.operation in {"mouse_move", "mouse_click"}:
            if self.x_ratio is None or self.y_ratio is None:
                raise ValueError("Mouse actions require x_ratio and y_ratio")
            if any(value is not None for value in (self.application, self.end_x_ratio, self.end_y_ratio,
                                                    self.duration_ms, self.delta_x, self.delta_y,
                                                    self.text, self.key, self.keys)):
                raise ValueError("Mouse actions accept only normalized coordinates and an optional click button")
            if self.operation == "mouse_click" and self.button is None:
                raise ValueError("Mouse click requires button")
            if self.operation == "mouse_move" and self.button is not None:
                raise ValueError("Mouse move does not accept button")
        elif self.operation == "mouse_drag":
            if any(value is None for value in (self.x_ratio, self.y_ratio,
                                               self.end_x_ratio, self.end_y_ratio, self.button)):
                raise ValueError("Mouse drag requires start and end coordinates and a button")
            if any(value is not None for value in (self.application, self.delta_x, self.delta_y,
                                                    self.text, self.key, self.keys)):
                raise ValueError("Mouse drag accepts only two normalized points, a button and optional duration")
        elif self.operation == "mouse_scroll":
            if self.delta_x is None and self.delta_y is None:
                raise ValueError("Mouse scroll requires a horizontal or vertical delta")
            if self.delta_x == 0 and self.delta_y == 0:
                raise ValueError("Mouse scroll deltas cannot both be zero")
            if (self.x_ratio is None) != (self.y_ratio is None):
                raise ValueError("Mouse scroll target requires both normalized coordinates")
            if any(value is not None for value in (self.application, self.button,
                                                    self.text, self.key, self.keys)):
                raise ValueError("Mouse scroll accepts only deltas and an optional normalized target")
            if any(value is not None for value in (self.end_x_ratio, self.end_y_ratio, self.duration_ms)):
                raise ValueError("Mouse scroll does not accept drag fields")
        elif self.operation == "keyboard_type":
            if self.text is None:
                raise ValueError("Keyboard typing requires text")
            if any(value is not None for value in (self.application, self.x_ratio, self.y_ratio,
                                                    self.end_x_ratio, self.end_y_ratio, self.duration_ms,
                                                    self.button, self.delta_x, self.delta_y,
                                                    self.key, self.keys)):
                raise ValueError("Keyboard typing accepts only text")
        elif self.operation == "key_press":
            if not self.key or not _KEY.fullmatch(self.key):
                raise ValueError("Key press requires a valid key")
            if any(value is not None for value in (self.application, self.x_ratio, self.y_ratio,
                                                    self.end_x_ratio, self.end_y_ratio, self.duration_ms,
                                                    self.button, self.delta_x, self.delta_y,
                                                    self.text, self.keys)):
                raise ValueError("Key press accepts only one key")
        elif self.operation == "hotkey":
            if not self.keys or any(not _KEY.fullmatch(key) for key in self.keys):
                raise ValueError("Hotkey requires valid keys")
            if any(value is not None for value in (self.application, self.x_ratio, self.y_ratio,
                                                    self.end_x_ratio, self.end_y_ratio, self.duration_ms,
                                                    self.button, self.delta_x, self.delta_y,
                                                    self.text, self.key)):
                raise ValueError("Hotkey accepts only a key sequence")
        return self


class DesktopGrant(BaseModel):
    """A user-approved capability grant for one workflow revision.

    Agent permission grants may last until the owner revokes them. One-off
    approval requests remain time-limited.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    workflow_revision_id: str = Field(min_length=1, max_length=128)
    approved_by: str = Field(min_length=1, max_length=128)
    capabilities: list[DesktopCapability] = Field(min_length=1, max_length=4)
    allowed_applications: list[Literal["firefox"]] = Field(min_length=1, max_length=8)
    action_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime | None
    access_mode: Literal["scoped", "unrestricted"] = "scoped"
    grant_kind: Literal["temporary", "agent_permission", "agent_session"] = "temporary"

    @model_validator(mode="after")
    def validate_grant(self):
        if len(self.capabilities) != len(set(self.capabilities)):
            raise ValueError("Desktop grant capabilities must be unique")
        if len(self.allowed_applications) != len(set(self.allowed_applications)):
            raise ValueError("Desktop grant applications must be unique")
        if self.grant_kind == "agent_permission" and self.expires_at is not None:
            raise ValueError("Persistent agent permissions must not have an expiry")
        if self.expires_at is not None and (self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None):
            raise ValueError("Desktop grant expiry must include a timezone")
        return self


def required_capability(action: DesktopAction) -> DesktopCapability:
    if action.operation == "launch_application":
        return "launch_application"
    if action.operation == "take_screenshot":
        return "screen_read"
    if action.operation in {"mouse_move", "mouse_click", "mouse_drag", "mouse_scroll"}:
        return "mouse_input"
    return "keyboard_input"


def desktop_action_sha256(action: DesktopAction) -> str:
    payload = action.model_dump(mode="json")
    # Preserve hashes for grants issued before the coordinate-space field was
    # added. Window-relative actions keep the field in their hash.
    if action.coordinate_space in {None, "screen_normalized"}:
        payload.pop("coordinate_space", None)
    encoded = json.dumps(payload, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def authorize_desktop_action(workflow_revision_id: str, action: DesktopAction,
                             grant: DesktopGrant, now: datetime | None = None) -> None:
    """Reject any action not explicitly covered by a live user grant."""
    if grant.workflow_revision_id != workflow_revision_id:
        raise ValueError("Desktop grant does not match workflow revision")
    if grant.expires_at is not None and (now or datetime.now(timezone.utc)) >= grant.expires_at:
        raise ValueError("Desktop grant is expired")
    capability = required_capability(action)
    if capability not in grant.capabilities:
        raise ValueError("Desktop grant does not include required capability")
    if action.application is not None and action.application not in grant.allowed_applications:
        raise ValueError("Desktop grant does not include application")
    if grant.access_mode == "scoped":
        if grant.action_sha256 is None:
            raise ValueError("Scoped desktop grant is not bound to an exact action")
        if grant.action_sha256 != desktop_action_sha256(action):
            raise ValueError("Scoped desktop grant does not match approved action")
