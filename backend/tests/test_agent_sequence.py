"""Published order and visual preconditions gate model-requested desktop input."""
import base64
from io import BytesIO

import pytest
from PIL import Image

from app.models.pipeline import (CaptureScreenGeometry, CaptureWindowGeometry, Pipeline,
                                 PipelineStep, PipelineSubtask)
from app.workflows.compiler import compile_pipeline_to_document
from app.workflows.agent_sequence import DesktopAgentSequence


def sequence():
    pipeline = Pipeline(id='sequence-test', screen_geometry=CaptureScreenGeometry(width=100, height=100),
                        subtasks=[PipelineSubtask(id='clicks', steps=[
                            PipelineStep(action_type='click', target='Test task board @ (50,50)',
                                         mouse_x=50, mouse_y=50, mouse_button='left',
                                         target_window_title='Test task board',
                                         target_window_geometry=CaptureWindowGeometry(
                                             title='Test task board', width=100, height=100)),
                            PipelineStep(action_type='click', target='Test task board @ (50,50)',
                                         mouse_x=50, mouse_y=50, mouse_button='left',
                                         target_window_title='Test task board',
                                         target_window_geometry=CaptureWindowGeometry(
                                             title='Test task board', width=100, height=100)),
                        ])])
    return DesktopAgentSequence(compile_pipeline_to_document(pipeline).model_dump(mode='json'))


def screenshot(color, size=(100, 100)):
    data = BytesIO()
    Image.new('RGB', size, color).save(data, format='PNG')
    return {'status': 'executed', '_agent_image_data_url': 'data:image/png;base64,' +
            base64.b64encode(data.getvalue()).decode()}


def test_input_cannot_skip_initial_screenshot_or_geometry_check():
    guard = sequence()
    click = next(step.desktop_action for step in guard.steps
                 if step.desktop_action and step.desktop_action.operation == 'mouse_click')
    with pytest.raises(ValueError, match='out of order'):
        guard.authorize(click)
    with pytest.raises(ValueError, match='verification failed'):
        guard.record(guard.steps[0].desktop_action, screenshot('white', (200, 100)))
    with pytest.raises(ValueError, match='verification failed'):
        guard.authorize(click)


def test_failed_visual_check_stops_subsequent_input():
    guard = sequence()
    for result in [screenshot('white'), {'status': 'executed'}]:
        guard.record(guard.steps[guard.position].desktop_action, result)
    with pytest.raises(ValueError, match='verification failed'):
        guard.record(guard.steps[guard.position].desktop_action, screenshot('white'))
    with pytest.raises(ValueError, match='verification failed'):
        guard.require_complete()


def test_capture_bound_agent_executes_sequence_deterministically_once(monkeypatch):
    from app.desktop import agent_control
    guard = sequence()
    responses = iter([screenshot('white'), {'status': 'executed'}, screenshot('black'),
                      screenshot('black'), {'status': 'executed'}, screenshot('white')])
    executed = []

    def execute(*args, **kwargs):
        executed.append(args[2]['operation'])
        if args[2]['operation'] == 'mouse_click':
            assert kwargs['target_window_title'] == 'Test task board'
        return next(responses)

    monkeypatch.setattr(agent_control, 'request_or_execute_agent_desktop_action', execute)
    tool = agent_control.desktop_control_tool('agent', 1, workflow_sequence=guard)
    assert tool.input_schema['properties']['operation']['enum'] == ['execute_published_workflow']
    result = tool.execute({'operation': 'execute_published_workflow'})
    guard.require_complete()
    assert executed.count('mouse_click') == 2
    assert not guard.images
    assert len(executed) == 6
    assert result['status'] == 'executed'
    assert len(result['_desktop_action_results']) == 6
    assert tool.execute({'operation': 'execute_published_workflow'})['status'] == 'failed'
    assert len(executed) == 6


def test_capture_bound_agent_stops_on_first_failed_check(monkeypatch):
    from app.desktop import agent_control
    guard = sequence()
    responses = iter([screenshot('white'), {'status': 'executed'}, screenshot('white')])
    executed = []

    def execute(*args, **kwargs):
        executed.append(args[2]['operation'])
        return next(responses)

    monkeypatch.setattr(agent_control, 'request_or_execute_agent_desktop_action', execute)
    tool = agent_control.desktop_control_tool('agent', 1, workflow_sequence=guard)
    result = tool.execute({'operation': 'execute_published_workflow'})
    assert result['status'] == 'failed'
    assert 'verification failed' in result['error'].lower()
    assert executed == ['take_screenshot', 'mouse_click', 'take_screenshot']
    assert len(result['_desktop_action_results']) == 3
    assert result['_desktop_action_results'][-1]['status'] == 'failed'


def test_agent_cannot_claim_completion_with_unexecuted_steps():
    guard = sequence()
    guard.record(guard.steps[0].desktop_action, screenshot('white'))
    with pytest.raises(ValueError, match='before completing'):
        guard.require_complete()


def test_pointer_workflow_without_recorded_window_title_is_rejected():
    document = compile_pipeline_to_document(Pipeline(
        id='missing-window', main_task='Click a target',
        screen_geometry=CaptureScreenGeometry(width=100, height=100),
        subtasks=[PipelineSubtask(id='task', steps=[
            PipelineStep(action_type='click', target='Unknown Window @ (50,50)',
                         mouse_x=50, mouse_y=50, mouse_button='left'),
        ])],
    )).model_dump(mode='json')
    with pytest.raises(ValueError, match='fully reviewed desktop workflow'):
        DesktopAgentSequence(document)


@pytest.mark.parametrize('matched', [True, False])
def test_final_result_check_is_required_after_all_actions(monkeypatch, matched):
    from app.workflows.schema import DesktopTextOutcome, WorkflowStep
    from app.desktop.contracts import DesktopAction
    from app.desktop import screen_verification
    guard = sequence()
    document = {'schema_version': 1, 'name': 'Result checked',
                'steps': [step.model_dump(mode='json') for step in guard.steps]}
    document['steps'].append(WorkflowStep(
        id='final', kind='desktop_action', approval_required=True,
        desktop_action=DesktopAction(operation='take_screenshot'),
        depends_on=[step.id for step in guard.steps]).model_dump(mode='json'))
    document['desktop_outcome'] = DesktopTextOutcome(
        baseline_screenshot_step_id=guard.steps[0].id, screenshot_step_id='final', expected_text='Task added', expected_width=100,
        expected_height=100).model_dump(mode='json')
    guard = DesktopAgentSequence(document)
    for result in [screenshot('white'), {'status': 'executed'}, screenshot('black'),
                   screenshot('black'), {'status': 'executed'}, screenshot('white'),
                   screenshot('white')]:
        guard.record(guard.steps[guard.position].desktop_action, result)
    calls = []
    def recognize(image, expectation):
        calls.append((image, expectation.expected_text))
        return {'passed': matched, 'operation': 'screen_text_present',
                'reason': None if matched else 'expected_result_text_not_found'}
    monkeypatch.setattr(screen_verification, 'verify_screen_text', recognize)
    if matched:
        guard.require_complete()
    else:
        with pytest.raises(ValueError, match='Final task result'):
            guard.require_complete()
    assert guard.outcome_result['passed'] is matched
    assert len(calls) == 1 and calls[0][0] and calls[0][1] == 'Task added'
    assert not guard.images
