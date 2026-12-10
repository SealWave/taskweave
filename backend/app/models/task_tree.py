"""
Task tree and automation plan data models for the Agent Orchestration Layer.
"""
from dataclasses import dataclass, field
from typing import Optional
import uuid


@dataclass
class TaskNode:
    """A single node in the task decomposition tree."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    depends_on: list = field(default_factory=list)   # list of TaskNode ids
    estimated_type: str = "deterministic"             # deterministic | llm_required | web_required
    inputs: list = field(default_factory=list)        # list[str] — keys expected from prior steps
    outputs: list = field(default_factory=list)       # list[str] — keys this step will produce

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "depends_on": self.depends_on,
            "estimated_type": self.estimated_type,
            "inputs": self.inputs,
            "outputs": self.outputs,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TaskNode":
        return cls(
            id=d.get("id", str(uuid.uuid4())),
            name=d.get("name", ""),
            description=d.get("description", ""),
            depends_on=d.get("depends_on", []),
            estimated_type=d.get("estimated_type", "deterministic"),
            inputs=d.get("inputs", []),
            outputs=d.get("outputs", []),
        )


@dataclass
class TaskTree:
    """Hierarchical decomposition of a Pipeline into plannable tasks."""
    pipeline_id: str = ""
    main_task: str = ""
    goal: str = ""
    requires_research: bool = False
    nodes: list = field(default_factory=list)   # list[TaskNode] — topologically sorted

    def to_dict(self) -> dict:
        return {
            "pipeline_id": self.pipeline_id,
            "main_task": self.main_task,
            "goal": self.goal,
            "requires_research": self.requires_research,
            "nodes": [n.to_dict() for n in self.nodes],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TaskTree":
        return cls(
            pipeline_id=d.get("pipeline_id", ""),
            main_task=d.get("main_task", ""),
            goal=d.get("goal", ""),
            requires_research=d.get("requires_research", False),
            nodes=[TaskNode.from_dict(n) for n in d.get("nodes", [])],
        )


@dataclass
class BotSpec:
    """Specification for a bot that the Bot Builder Agent will create."""
    name: str = ""                          # snake_case, e.g. "linkedin_open_post_editor"
    description: str = ""
    input_params: dict = field(default_factory=dict)   # param_name -> type description
    output_keys: dict = field(default_factory=dict)    # key -> type description
    required_capabilities: list = field(default_factory=list)  # ["mouse_click", "keyboard_type"]
    target_app: str = ""
    target_url: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_params": self.input_params,
            "output_keys": self.output_keys,
            "required_capabilities": self.required_capabilities,
            "target_app": self.target_app,
            "target_url": self.target_url,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "BotSpec":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class PlanStep:
    """One step in an AutomationPlan."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    step_type: str = "new_bot"   # existing_bot | new_bot | llm_inline | web_agent
    bot_name: Optional[str] = None       # if existing_bot or new_bot (after build)
    typed_bot_draft_id: Optional[str] = None
    bot_spec: Optional[dict] = None      # if new_bot (BotSpec as dict)
    llm_prompt: Optional[str] = None     # if llm_inline
    web_action: Optional[dict] = None    # if web_agent
    inputs: dict = field(default_factory=dict)    # key mappings from prior step outputs
    outputs: list = field(default_factory=list)   # list[str] — keys this step produces
    depends_on: list = field(default_factory=list)
    status: str = "pending"   # pending | built | ready | failed

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "step_type": self.step_type,
            "bot_name": self.bot_name,
            "typed_bot_draft_id": self.typed_bot_draft_id,
            "bot_spec": self.bot_spec,
            "llm_prompt": self.llm_prompt,
            "web_action": self.web_action,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "depends_on": self.depends_on,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PlanStep":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class AutomationPlan:
    """Complete executable plan produced by the Bot Planner Agent."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    pipeline_id: str = ""
    created_at: str = ""
    status: str = "planned"   # planned = review required | building | ready | running | completed | failed
    steps: list = field(default_factory=list)   # list[PlanStep]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pipeline_id": self.pipeline_id,
            "created_at": self.created_at,
            "status": self.status,
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AutomationPlan":
        return cls(
            id=d.get("id", str(uuid.uuid4())),
            pipeline_id=d.get("pipeline_id", ""),
            created_at=d.get("created_at", ""),
            status=d.get("status", "planned"),
            steps=[PlanStep.from_dict(s) for s in d.get("steps", [])],
        )
