"""Schema for reusable typed bot workflow fragments."""

import uuid

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.workflows.schema import OutputSpec, WorkflowDocument, validate_graph


class BotDefinition(BaseModel):
    """A user-owned workflow fragment with explicit inputs, outputs, and scope."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    inputs: dict[str, OutputSpec] = Field(default_factory=dict)
    outputs: dict[str, OutputSpec] = Field(default_factory=dict)
    allowed_domains: list[str] = Field(default_factory=list, max_length=16)
    provenance: dict[str, str] = Field(default_factory=dict)
    workflow: WorkflowDocument

    @model_validator(mode="after")
    def validate_contract(self):
        if len(self.allowed_domains) != len(set(self.allowed_domains)):
            raise ValueError("Bot allowed domains must be unique")
        for domain in self.allowed_domains:
            # Reuse the workflow URL/domain validator rather than accepting a
            # looser contract scope than browser execution uses.
            from app.workflows.schema import BrowserAction
            BrowserAction(operation="navigate", domain=domain, url=f"https://{domain}/")
        validate_graph(self.workflow)
        if any(step.kind == "bot_call" for step in self.workflow.steps):
            raise ValueError("Typed bot workflows cannot contain nested bot calls")
        browser_domains = {
            step.browser_action.domain for step in self.workflow.steps
            if step.kind == "browser_action" and step.browser_action is not None
        }
        if not browser_domains.issubset(set(self.allowed_domains)):
            raise ValueError("Bot browser actions must stay within allowed domains")
        return self
