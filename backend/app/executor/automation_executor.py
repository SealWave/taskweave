"""Live automation boundary. Only the separate simulation module is enabled."""
from typing import Callable, Optional

from app.executor.bot_runner import LiveExecutionDisabledError


class PlanNotFoundError(Exception):
    """Retained for API compatibility with older callers."""


def execute_plan(plan_id: str, sse_callback: Optional[Callable[[dict], None]] = None) -> dict:
    raise LiveExecutionDisabledError(
        "Live automation execution is disabled; use plan simulation"
    )
