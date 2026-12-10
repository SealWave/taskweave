"""Compatibility boundary for the retired generated-Python bot builder."""


class TypedBotBuildRequired(RuntimeError):
    """Raised when a caller tries to create an executable Python bot."""


def build_bot(*_args, **_kwargs):
    """Fail closed; callers must create a typed draft from a trusted pipeline."""
    raise TypedBotBuildRequired(
        "Generated Python bots are retired. Build a typed draft from a recorded pipeline subtask."
    )
