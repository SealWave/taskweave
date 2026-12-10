"""Strict, versioned capability *drafts*. A valid draft is never an execution grant."""

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.task_tree import PlanStep


CAPABILITY_NAMES = Literal[
    "app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click",
    "mouse_drag", "mouse_scroll", "screenshot",
    "browser_navigate", "browser_read", "browser_write", "file_read",
    "file_write", "api_request", "model_call",
]
APP_CAPS = {"app_launch", "keyboard_type", "key_press", "mouse_move", "mouse_click", "mouse_drag", "mouse_scroll", "screenshot"}
DOMAIN_CAPS = {"browser_navigate", "browser_read", "browser_write", "api_request"}
FILE_CAPS = {"file_read", "file_write"}
APP_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)+\Z")
DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")


def _exact_file_path(value: str) -> bool:
    if not value or any(char in value for char in "*?[]\x00"):
        return False
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or value != os.path.normpath(value):
        return False
    if path == Path("/") or path == Path.home():
        return False
    # A draft may name a future file, but an existing symlink must not disguise its scope.
    current = Path("/")
    for part in path.parts[1:]:
        current = current / part
        if current.is_symlink():
            return False
    return True


class CapabilityScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: CAPABILITY_NAMES
    apps: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_scopes(self):
        scopes = {"apps": self.apps, "domains": self.domains, "files": self.files}
        required = "apps" if self.name in APP_CAPS else "domains" if self.name in DOMAIN_CAPS else "files" if self.name in FILE_CAPS else None
        for kind, values in scopes.items():
            if (kind == required and not values) or (kind != required and values):
                raise ValueError(f"{self.name} requires only a nonempty {required or 'no'} scope")
            if len(values) != len(set(values)) or len(values) > 16:
                raise ValueError("Scope entries must be unique and limited")
        if any(not APP_ID.fullmatch(value) for value in self.apps):
            raise ValueError("Apps require exact lowercase installed-app identifiers")
        if any(not DOMAIN.fullmatch(value) or value.endswith(".local") or value == "localhost" for value in self.domains):
            raise ValueError("Domains require exact lowercase public hostnames")
        if any(not _exact_file_path(value) for value in self.files):
            raise ValueError("Files require narrow absolute non-symlink paths")
        return self


class ManifestProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    origin: Literal["local_draft"]
    reviewer_label: str = Field(min_length=1, max_length=100)
    created_at: datetime

    @model_validator(mode="after")
    def validate_time(self):
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Provenance timestamp must include a timezone")
        if not self.reviewer_label.strip():
            raise ValueError("Reviewer label cannot be blank")
        return self


class CapabilityManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    plan_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    step_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    capabilities: list[CapabilityScope] = Field(min_length=1, max_length=32)
    provenance: ManifestProvenance

    @model_validator(mode="after")
    def validate_unique_capabilities(self):
        names = [item.name for item in self.capabilities]
        if len(names) != len(set(names)):
            raise ValueError("A capability may appear only once; combine exact scopes")
        return self


def step_digest(step: PlanStep) -> str:
    """Bind a draft to the full persisted step, including code-related metadata."""
    payload = json.dumps(step.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
