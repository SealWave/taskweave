"""Publish-time expansion of immutable, static typed-bot revisions."""

from app.bots.contracts import BotDefinition
from app.bots.store import get_bot_revision
from app.workflows.schema import WorkflowDocument, WorkflowStep, validate_graph


def _expanded_id(call_id: str, nested_id: str, call_index: int, step_index: int) -> str:
    candidate = f"{call_id}__{nested_id}"
    return candidate if len(candidate) <= 64 else f"bot{call_index}_{step_index}"


def expand_static_bot_calls(document: WorkflowDocument) -> WorkflowDocument:
    """Inline static bot revisions before a workflow is published.

    Parameterized bot input/output binding is intentionally rejected until the
    runtime has a typed value-reference and snapshot model.
    """
    call_data: dict[str, tuple[BotDefinition, dict[str, str], list[str]]] = {}
    for call_index, step in enumerate(document.steps):
        if step.kind != "bot_call":
            continue
        revision = get_bot_revision(step.bot_revision_id)
        if revision is None:
            raise ValueError(f"Bot revision {step.bot_revision_id} not found")
        definition = BotDefinition.model_validate(revision["definition"])
        if definition.inputs or definition.outputs or step.inputs or step.outputs:
            raise ValueError("Parameterized bot composition requires typed runtime-value bindings")
        if any(fragment_step.kind == "bot_call" for fragment_step in definition.workflow.steps):
            raise ValueError("Nested bot calls are not allowed in a typed bot revision")
        id_map = {fragment_step.id: _expanded_id(step.id, fragment_step.id, call_index, index)
                  for index, fragment_step in enumerate(definition.workflow.steps)}
        depended_on = {dependency for fragment_step in definition.workflow.steps
                        for dependency in fragment_step.depends_on}
        terminals = [id_map[fragment_step.id] for fragment_step in definition.workflow.steps
                     if fragment_step.id not in depended_on]
        call_data[step.id] = (definition, id_map, terminals)

    def resolve_dependencies(dependencies: list[str]) -> list[str]:
        result: list[str] = []
        for dependency in dependencies:
            replacements = call_data[dependency][2] if dependency in call_data else [dependency]
            for replacement in replacements:
                if replacement not in result:
                    result.append(replacement)
        return result

    expanded_steps: list[WorkflowStep] = []
    provenance = dict(document.provenance)
    for call_index, step in enumerate(document.steps):
        if step.kind != "bot_call":
            updated = step.model_copy(deep=True)
            updated.depends_on = resolve_dependencies(step.depends_on)
            expanded_steps.append(updated)
            continue
        _definition, id_map, _terminals = call_data[step.id]
        provenance[f"bot_call_{step.id}_revision_id"] = step.bot_revision_id
        for fragment_index, fragment_step in enumerate(_definition.workflow.steps):
            updated = fragment_step.model_copy(deep=True)
            updated.id = id_map[fragment_step.id]
            if fragment_step.depends_on:
                updated.depends_on = [id_map[dependency] for dependency in fragment_step.depends_on]
            else:
                updated.depends_on = resolve_dependencies(step.depends_on)
            if updated.verifier_step_id:
                updated.verifier_step_id = id_map[updated.verifier_step_id]
            expanded_steps.append(updated)
    expanded = document.model_copy(update={"steps": expanded_steps, "provenance": provenance})
    validate_graph(expanded)
    return expanded
