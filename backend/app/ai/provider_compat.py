"""Narrow compatibility checks for OpenAI-compatible model endpoints."""

from openai import BadRequestError


def is_response_format_rejection(exc: BadRequestError) -> bool:
    """Recognize explicit refusal of the JSON response_format parameter only."""
    body = exc.body
    error = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(error, dict):
        return (error.get("param") == "response_format"
                and error.get("code") in {"unsupported_parameter", "unsupported_value"})
    if isinstance(error, str):
        normalized = error.lower()
        return ("response_format" in normalized
                and any(marker in normalized for marker in ("must be", "unsupported", "not supported")))
    return False
