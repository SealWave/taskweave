import pytest


def test_legacy_python_bot_builder_fails_closed():
    from app.agents.bot_builder import TypedBotBuildRequired, build_bot

    with pytest.raises(TypedBotBuildRequired, match="typed draft"):
        build_bot({"name": "unsafe", "description": "arbitrary generated code"})
