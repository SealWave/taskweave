"""No live plan may run until an isolated worker and approval policy exist."""
import pytest


def test_execute_plan_fails_closed(tmp_db):
    from app.executor.automation_executor import execute_plan
    from app.executor.bot_runner import LiveExecutionDisabledError
    with pytest.raises(LiveExecutionDisabledError, match="disabled"):
        execute_plan("any-plan")
