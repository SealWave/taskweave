"""Provider metadata helpers. Credentials are read from process memory only."""

from __future__ import annotations

import httpx
import hashlib
import threading
import time

from app.ai.profiles import GEMINI_FREE_MODELS

_inventory_lock = threading.Lock()
_inventory_cache: dict[bytes, tuple[float, list[str], list[dict[str, int | str | bool | None]]]] = {}


def gemini_free_model_inventory(api_key: str) -> tuple[list[str], list[dict[str, int | str | bool | None]]]:
    """Return only approved free-tier Gemini models and their API-reported limits."""
    if not api_key or api_key == "no-key":
        raise ValueError("Gemini API key is not configured")
    key_fingerprint = hashlib.sha256(api_key.encode("utf-8")).digest()
    now = time.monotonic()
    with _inventory_lock:
        cached = _inventory_cache.get(key_fingerprint)
        if cached and now - cached[0] < 300:
            return list(cached[1]), [dict(item) for item in cached[2]]
    response = httpx.get(
        "https://generativelanguage.googleapis.com/v1beta/models",
        headers={"x-goog-api-key": api_key},
        timeout=10.0,
    )
    response.raise_for_status()
    payload = response.json()
    entries = payload.get("models", []) if isinstance(payload, dict) else []
    models: list[str] = []
    details: list[dict[str, int | str | bool | None]] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str):
            continue
        model_id = raw_name.removeprefix("models/")
        if model_id not in GEMINI_FREE_MODELS:
            continue
        methods = item.get("supportedGenerationMethods")
        if isinstance(methods, list) and "generateContent" not in methods:
            continue
        models.append(model_id)
        limit = item.get("inputTokenLimit")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            limit = None
        output_limit = item.get("outputTokenLimit")
        if isinstance(output_limit, bool) or not isinstance(output_limit, int) or output_limit <= 0:
            output_limit = None
        details.append({"id": model_id, "context_length": limit,
                        "max_context_length": limit, "max_output_tokens": output_limit,
                        "tier": "free-tier"})
    order = {"gemini-3.5-flash-lite": 0, "gemini-3.8-flash": 1,
             "gemini-3.1-flash-lite": 2}
    details.sort(key=lambda row: order.get(str(row["id"]), 99))
    models = [str(row["id"]) for row in details]
    with _inventory_lock:
        _inventory_cache.clear()
        _inventory_cache[key_fingerprint] = (now, list(models), [dict(item) for item in details])
    return models, details
