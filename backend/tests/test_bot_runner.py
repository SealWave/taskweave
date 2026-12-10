"""Live generated-code execution must remain disabled at the runner boundary."""
import pytest


def test_run_bot_fails_closed_even_for_registered_code(tmp_db, tmp_path):
    from app.db.automation_store import register_bot_tool
    from app.executor.bot_runner import run_bot, LiveExecutionDisabledError

    marker = tmp_path / "executed.txt"
    script = f"open({str(marker)!r}, 'w').write('unsafe')\ndef run(context): return {{}}"
    register_bot_tool("unsafe_test", "test", {}, script, "test")
    with pytest.raises(LiveExecutionDisabledError, match="disabled"):
        run_bot("unsafe_test", {})
    assert not marker.exists()


def test_run_bot_fails_closed_for_unknown_name(tmp_db):
    from app.executor.bot_runner import run_bot, LiveExecutionDisabledError
    with pytest.raises(LiveExecutionDisabledError):
        run_bot("missing", {})
