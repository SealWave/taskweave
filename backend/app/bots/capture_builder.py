"""Build a typed bot draft from one trusted, recorded pipeline subtask."""

from dataclasses import replace

from app.bots.contracts import BotDefinition
from app.bots.store import create_bot_draft, init_bot_tables
from app.models.pipeline import Pipeline


def create_capture_bot_draft(pipeline: Pipeline, task_node_id: str,
                             name: str, description: str) -> dict:
    """Compile the matching recorded subtask; unsupported actions become stop steps."""
    source = next((item for item in pipeline.subtasks if item.id == task_node_id), None)
    if source is None:
        raise ValueError("Planned bot task is not present in the source pipeline")
    from app.workflows.compiler import compile_pipeline_to_document

    task_pipeline = replace(pipeline, subtasks=[source])
    workflow = compile_pipeline_to_document(task_pipeline)
    allowed_domains = sorted({
        step.browser_action.domain for step in workflow.steps
        if step.browser_action is not None
    })
    definition = BotDefinition(
        name=name[:100],
        description=(description or source.description or source.name or name)[:2000],
        allowed_domains=allowed_domains,
        provenance={
            "pipeline_id": pipeline.id,
            "task_node_id": task_node_id,
            "compiler": "typed_capture_v2",
        },
        workflow=workflow,
    )
    init_bot_tables()
    return create_bot_draft(definition, source_pipeline_id=pipeline.id,
                            source_task_node_id=task_node_id)
