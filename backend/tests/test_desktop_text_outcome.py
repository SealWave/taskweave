from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from app.desktop.screen_verification import verify_screen_text
from app.workflows.schema import DesktopTextOutcome, WorkflowDocument, validate_graph


def png():
    stream = BytesIO()
    Image.new('RGB', (320, 240), 'white').save(stream, format='PNG')
    return stream.getvalue()


def expectation():
    return DesktopTextOutcome(baseline_screenshot_step_id='baseline', screenshot_step_id='final', expected_text='Task added',
                              expected_width=320, expected_height=240)


@pytest.mark.parametrize('text,passed', [('Task added\n', True), ('  TASK   ADDED  \n', True),
                                       ('Task not added\n', False), ('Not Task added\n', False),
                                       ('Task added failed\n', False), ('', False)])
def test_text_outcome_requires_a_complete_matching_line(monkeypatch, text, passed):
    import shutil
    import subprocess
    monkeypatch.setattr(shutil, 'which', lambda _: '/usr/bin/tesseract')
    calls = []
    def recognize(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=text.encode())
    monkeypatch.setattr(subprocess, 'run', recognize)
    result = verify_screen_text(png(), expectation())
    assert result['passed'] is passed
    assert calls[0][1]['timeout'] == 5
    assert 'shell' not in calls[0][1]
    assert 'Task added' not in str(result)  # OCR text is not part of audit evidence.


def test_text_outcome_fails_for_missing_engine_or_wrong_geometry(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, 'which', lambda _: None)
    assert verify_screen_text(png(), expectation())['reason'] == 'local_text_recognition_unavailable'
    check = expectation().model_copy(update={'expected_width': 640})
    assert verify_screen_text(png(), check)['reason'] == 'screen_geometry_changed'


def test_compile_route_binds_final_screenshot_after_entire_workflow(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.pipeline_store import init_pipeline_tables, save_pipeline
    from app.workflows.store import init_workflow_tables
    from app.workflows.ledger import init_ledger_table
    from app.models.pipeline import Pipeline, PipelineSubtask, PipelineStep, CaptureScreenGeometry
    init_pipeline_tables(); init_workflow_tables(); init_ledger_table()
    save_pipeline(Pipeline(id='outcome-pipeline', screen_geometry=CaptureScreenGeometry(width=320, height=240),
                           subtasks=[PipelineSubtask(id='task', steps=[
                               PipelineStep(action_type='type', value='test'),
                           ])]))
    response = TestClient(app).post('/api/pipelines/outcome-pipeline/workflow-draft',
                                    json={'expected_result_text': 'Task added'})
    assert response.status_code == 201
    document = WorkflowDocument.model_validate(response.json()['document'])
    validate_graph(document)
    assert document.desktop_outcome.expected_text == 'Task added'
    final = document.steps[-1]
    assert final.approval_required
    assert final.id == document.desktop_outcome.screenshot_step_id
    final.depends_on = []
    with pytest.raises(ValueError, match='after every desktop step'):
        validate_graph(document)
