"""Live bot execution boundary. No generated Python is executed in-process."""


class BotNotFoundError(Exception):
    """Retained for callers that need to distinguish missing registry entries."""


class LiveExecutionDisabledError(RuntimeError):
    """Executable bots require an isolated worker and approval policy."""


def run_bot(bot_name: str, context: dict) -> dict:
    raise LiveExecutionDisabledError(
        "Live bot execution is disabled until isolated execution and approval are available"
    )
