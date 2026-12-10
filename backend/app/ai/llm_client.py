"""
LLM client factory for PCOS — supports any OpenAI-compatible provider.

Providers: LM Studio (local), Gemini, DeepSeek, OpenAI, Ollama, or custom URL.
Config persisted to ~/.pcos/lm_config.json.
"""
import os
import json
from pathlib import Path
from openai import OpenAI
from app.ai.profiles import GEMINI_FREE_MODELS

_CONFIG_FILE = Path.home() / ".pcos" / "lm_config.json"

PROVIDER_PRESETS = {
    "lm_studio": {
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key": "lm-studio",
        "default_model": "gemma-4-e4b-it-ultra-uncensored-heretic",
        "label": "LM Studio (Local)",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key_env": "GEMINI_API_KEY",
        "default_model": "gemini-3.5-flash-lite",
        "label": "Google Gemini",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "default_model": "deepseek-chat",
        "label": "DeepSeek",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
        "label": "OpenAI",
    },
    "ollama": {
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key": "ollama",
        "default_model": "llama3.2",
        "label": "Ollama (Local)",
    },
    "custom": {
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key": "custom",
        "default_model": "",
        "label": "Custom",
    },
}

_DEFAULTS = {
    "provider": "lm_studio",
    "base_url": "http://127.0.0.1:1234/v1",
    "api_key": "lm-studio",
    "model": "gemma-4-e4b-it-ultra-uncensored-heretic",
}


def _load_config() -> dict:
    if _CONFIG_FILE.exists():
        try:
            saved = json.loads(_CONFIG_FILE.read_text())
            if not isinstance(saved, dict):
                raise ValueError("Invalid model provider configuration")
            # Remove secrets written by older versions that stored cloud keys in JSON.
            if "api_key" in saved:
                saved.pop("api_key", None)
                _CONFIG_FILE.write_text(json.dumps(saved, indent=2))
                try:
                    _CONFIG_FILE.chmod(0o600)
                except OSError:
                    pass
            return {**_DEFAULTS, **saved}
        except Exception:
            pass
    return dict(_DEFAULTS)


def save_config(url: str, model: str, provider: str = "lm_studio",
                context_length: int | None = None) -> None:
    """Persist non-secret provider settings; cloud credentials stay in the process env."""
    try:
        if provider == "gemini":
            if model not in GEMINI_FREE_MODELS:
                raise ValueError("Only supported free-tier Gemini models can be selected")
            url = PROVIDER_PRESETS["gemini"]["base_url"]
        _CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        cfg = {"provider": provider, "base_url": url, "model": model}
        if isinstance(context_length, int) and not isinstance(context_length, bool) and context_length > 0:
            cfg["context_length"] = context_length
        _CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
        try:
            _CONFIG_FILE.chmod(0o600)
        except OSError:
            pass
        os.environ["PCOS_LM_STUDIO_URL"] = url
        os.environ["PCOS_LM_MODEL"] = model
    except ValueError:
        raise
    except Exception as e:
        print(f"Warning: could not save LM config: {e}")


def get_lm_url() -> str:
    cfg = _load_config()
    provider = cfg.get("provider", "lm_studio")
    url = os.environ.get("PCOS_LM_STUDIO_URL", "") or cfg.get("base_url", _DEFAULTS["base_url"])
    if provider == "gemini":
        return PROVIDER_PRESETS["gemini"]["base_url"]
    if not url.endswith("/v1"):
        url = url.rstrip("/") + "/v1"
    return url


def get_lm_model() -> str:
    model = os.environ.get("PCOS_LM_MODEL", "") or _load_config().get("model", _DEFAULTS["model"])
    if get_active_provider() == "gemini" and model not in GEMINI_FREE_MODELS:
        return PROVIDER_PRESETS["gemini"]["default_model"]
    return model


def get_lm_context_length() -> int | None:
    raw = os.environ.get("PCOS_LM_CONTEXT_LENGTH")
    if raw and raw.isdigit() and int(raw) > 0:
        return int(raw)
    value = _load_config().get("context_length")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def get_lm_api_key() -> str:
    cfg = _load_config()
    provider = cfg.get("provider", "lm_studio")
    preset = PROVIDER_PRESETS.get(provider, {})
    key_env = preset.get("api_key_env")
    if key_env:
        return os.environ.get(key_env, "no-key")
    if provider == "lm_studio":
        return preset.get("api_key", "lm-studio")
    return preset.get("api_key", "custom")


def get_active_provider() -> str:
    return _load_config().get("provider", "lm_studio")


def get_client() -> OpenAI:
    """Return a fresh OpenAI client for the configured provider."""
    return OpenAI(
        base_url=get_lm_url(),
        api_key=get_lm_api_key(),
        timeout=300.0,
        max_retries=0,
    )
