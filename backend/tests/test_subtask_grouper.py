from app.processing.subtask_grouper import group_into_subtasks
from app.models.pipeline import PipelineStep


def _step(ts, action="click", target="Chrome @ (0,0)"):
    return PipelineStep(timestamp=ts, action_type=action, target=target)


def test_empty_steps_returns_empty():
    assert group_into_subtasks([]) == []


def test_single_step_creates_one_subtask():
    result = group_into_subtasks([_step(1.0)])
    assert len(result) == 1
    assert len(result[0].steps) == 1


def test_all_steps_accounted_for():
    steps = [_step(float(i)) for i in range(10)]
    subtasks = group_into_subtasks(steps)
    total = sum(len(st.steps) for st in subtasks)
    assert total == 10


def test_idle_gap_creates_new_subtask():
    steps = [
        _step(1.0),
        _step(2.0),
        _step(400.0),  # 398s gap > 30s threshold
        _step(401.0),
    ]
    subtasks = group_into_subtasks(steps)
    assert len(subtasks) >= 2


def test_app_category_switch_creates_new_subtask():
    steps = [
        _step(1.0, target="Google Chrome @ (100,100)"),
        _step(2.0, target="Google Chrome @ (200,200)"),
        _step(3.0, target="Visual Studio Code @ (50,50)"),  # editor vs browser
        _step(4.0, target="Visual Studio Code @ (60,60)"),
    ]
    subtasks = group_into_subtasks(steps)
    assert len(subtasks) >= 2


def test_no_step_dropped_or_duplicated():
    steps = [_step(float(i), target=f"App{i % 3} @ (0,0)") for i in range(20)]
    subtasks = group_into_subtasks(steps)
    all_step_ids = [s.id for st in subtasks for s in st.steps]
    original_ids = [s.id for s in steps]
    assert sorted(all_step_ids) == sorted(original_ids)


def test_subtask_duration_calculated():
    steps = [_step(10.0), _step(20.0), _step(30.0)]
    subtasks = group_into_subtasks(steps)
    assert subtasks[0].estimated_duration_s >= 0
