from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from .agent_router import VALID_PHASE_MODES

APP_CONFIG_DIR_NAME = "kicad-mcp"
SETTINGS_FILENAME = "settings.json"

VALID_API_TYPES: tuple[str, ...] = (
    "ollama",
    "openai_compatible",
    "anthropic",
)

BUILTIN_PROVIDERS: dict[str, dict[str, str]] = {
    "ollama": {
        "label": "Ollama (Offline Localhost)",
        "api_type": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "default_model": "kicad-offline",
    },
    "openai": {
        "label": "OpenAI API",
        "api_type": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
    },
    "gemini": {
        "label": "Google Gemini API (OpenAI-Compatible)",
        "api_type": "openai_compatible",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
    },
    "anthropic": {
        "label": "Anthropic Claude API",
        "api_type": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514",
    },
    "openrouter": {
        "label": "OpenRouter API",
        "api_type": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "google/gemini-2.5-flash",
    },
    "groq": {
        "label": "Groq API",
        "api_type": "openai_compatible",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
    },
    "lmstudio": {
        "label": "LM Studio (Localhost)",
        "api_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "local-model",
    },
}


def default_settings_path() -> Path:
    """Return the user-local settings path outside the git repository."""
    override = os.environ.get("KICAD_MCP_SETTINGS_PATH", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / APP_CONFIG_DIR_NAME / SETTINGS_FILENAME
    return Path.home() / ".config" / APP_CONFIG_DIR_NAME / SETTINGS_FILENAME


def default_settings() -> dict[str, Any]:
    """Return default offline-first KiCad MCP settings."""
    return {
        "version": 1,
        "allow_online_apis": False,
        "active_provider": "ollama",
        "providers": {
            "ollama": {
                "api_type": "ollama",
                "base_url": "http://127.0.0.1:11434",
                "api_key": "",
                "model": "kicad-offline",
            },
            "openai": {
                "api_type": "openai_compatible",
                "base_url": "https://api.openai.com/v1",
                "api_key": "",
                "model": "gpt-4o-mini",
            },
            "gemini": {
                "api_type": "openai_compatible",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "api_key": "",
                "model": "gemini-2.5-flash",
            },
            "anthropic": {
                "api_type": "anthropic",
                "base_url": "https://api.anthropic.com/v1",
                "api_key": "",
                "model": "claude-sonnet-4-20250514",
            },
            "openrouter": {
                "api_type": "openai_compatible",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key": "",
                "model": "google/gemini-2.5-flash",
            },
            "groq": {
                "api_type": "openai_compatible",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key": "",
                "model": "llama-3.3-70b-versatile",
            },
            "lmstudio": {
                "api_type": "openai_compatible",
                "base_url": "http://127.0.0.1:1234/v1",
                "api_key": "",
                "model": "local-model",
            },
        },
        "custom_apis": [],
        "connectors": {
            "digikey_client_id": "",
            "digikey_client_secret": "",
            "mouser_api_key": "",
            "octopart_client_id": "",
            "octopart_client_secret": "",
            "lcsc_offline_db_path": "",
        },
        "runtime": {
            "phase_mode": "auto",
            "num_ctx": 4096,
            "disable_thinking": True,
            "always_on_top": True,
            "confirm_edits": True,
            "default_workspace": "",
        },
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def normalize_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Merge arbitrary loaded JSON with defaults and sanitize key fields."""
    merged = _deep_merge(default_settings(), raw if isinstance(raw, dict) else {})
    merged["allow_online_apis"] = bool(merged.get("allow_online_apis", False))

    runtime = merged.get("runtime")
    if not isinstance(runtime, dict):
        runtime = default_settings()["runtime"]
        merged["runtime"] = runtime
    phase_mode = str(runtime.get("phase_mode") or "auto").strip().lower()
    runtime["phase_mode"] = phase_mode if phase_mode in VALID_PHASE_MODES else "auto"
    try:
        runtime["num_ctx"] = max(1024, min(131072, int(runtime.get("num_ctx", 4096))))
    except (TypeError, ValueError):
        runtime["num_ctx"] = 4096
    runtime["disable_thinking"] = bool(runtime.get("disable_thinking", True))
    runtime["always_on_top"] = bool(runtime.get("always_on_top", True))
    runtime["confirm_edits"] = bool(runtime.get("confirm_edits", True))
    runtime["default_workspace"] = str(runtime.get("default_workspace") or "").strip()

    cleaned_custom: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for entry in merged.get("custom_apis") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        base_url = str(entry.get("base_url") or "").strip()
        if not name or not base_url:
            continue
        api_type = str(entry.get("api_type") or "openai_compatible").strip().lower()
        if api_type not in VALID_API_TYPES:
            api_type = "openai_compatible"
        profile_id = str(entry.get("id") or f"custom:{name.lower().replace(' ', '_')}").strip()
        if profile_id in seen_ids:
            continue
        seen_ids.add(profile_id)
        cleaned_custom.append(
            {
                "id": profile_id,
                "name": name,
                "api_type": api_type,
                "base_url": base_url,
                "api_key": str(entry.get("api_key") or ""),
                "model": str(entry.get("model") or "").strip(),
            }
        )
    merged["custom_apis"] = cleaned_custom

    valid_provider_ids = set(merged["providers"].keys()) | {c["id"] for c in cleaned_custom}
    active = str(merged.get("active_provider") or "ollama").strip()
    if active not in valid_provider_ids:
        active = "ollama"
    merged["active_provider"] = active
    return merged


def load_settings(path: Path | None = None) -> dict[str, Any]:
    """Load persisted user settings, falling back to offline-first defaults."""
    target = path or default_settings_path()
    if not target.is_file():
        return default_settings()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_settings()
    return normalize_settings(raw)


def save_settings(settings: dict[str, Any], path: Path | None = None) -> Path:
    """Persist normalized settings to disk atomically."""
    target = path or default_settings_path()
    normalized = normalize_settings(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(normalized, indent=2), encoding="utf-8")
    tmp_path.replace(target)
    return target


def list_provider_choices(settings: dict[str, Any]) -> list[tuple[str, str]]:
    """Return [(provider_id, display_label)] for built-in and custom APIs."""
    choices: list[tuple[str, str]] = []
    for pid, meta in BUILTIN_PROVIDERS.items():
        choices.append((pid, f"{pid} — {meta['label']}"))
    for custom in settings.get("custom_apis") or []:
        cid = str(custom.get("id") or "")
        cname = str(custom.get("name") or cid)
        ctype = str(custom.get("api_type") or "openai_compatible")
        if cid:
            choices.append((cid, f"{cid} — {cname} ({ctype})"))
    return choices


def get_active_provider_config(settings: dict[str, Any]) -> dict[str, Any]:
    """Resolve the active provider configuration dict."""
    normalized = normalize_settings(settings)
    active_id = normalized["active_provider"]
    providers = normalized["providers"]
    if active_id in providers:
        cfg = dict(providers[active_id])
        cfg["id"] = active_id
        cfg["name"] = BUILTIN_PROVIDERS.get(active_id, {}).get("label", active_id)
        return cfg
    for custom in normalized["custom_apis"]:
        if custom["id"] == active_id:
            return dict(custom)
    cfg = dict(providers["ollama"])
    cfg["id"] = "ollama"
    cfg["name"] = BUILTIN_PROVIDERS["ollama"]["label"]
    return cfg


def upsert_custom_api(
    settings: dict[str, Any],
    *,
    name: str,
    base_url: str,
    api_type: str = "openai_compatible",
    api_key: str = "",
    model: str = "",
    profile_id: str | None = None,
) -> dict[str, Any]:
    """Add or update a custom API profile in settings and return the new settings dict."""
    cleaned_name = name.strip()
    cleaned_url = base_url.strip()
    if not cleaned_name:
        raise ValueError("Custom API name is required.")
    if not cleaned_url:
        raise ValueError("Custom API base URL is required.")
    cleaned_type = api_type.strip().lower()
    if cleaned_type not in VALID_API_TYPES:
        raise ValueError(f"Unsupported api_type '{api_type}'. Expected one of {VALID_API_TYPES}.")

    slug = "".join(ch if ch.isalnum() else "_" for ch in cleaned_name.lower()).strip("_") or "api"
    cid = (profile_id or f"custom:{slug}").strip()
    if not cid.startswith("custom:"):
        cid = f"custom:{cid}"

    updated = normalize_settings(settings)
    entry = {
        "id": cid,
        "name": cleaned_name,
        "api_type": cleaned_type,
        "base_url": cleaned_url,
        "api_key": api_key,
        "model": model.strip(),
    }
    replaced = False
    for idx, existing in enumerate(updated["custom_apis"]):
        if existing["id"] == cid:
            updated["custom_apis"][idx] = entry
            replaced = True
            break
    if not replaced:
        updated["custom_apis"].append(entry)
    return normalize_settings(updated)


def remove_custom_api(settings: dict[str, Any], profile_id: str) -> dict[str, Any]:
    """Delete a custom API profile by id; falls back to 'ollama' if it was active."""
    updated = normalize_settings(settings)
    updated["custom_apis"] = [
        item for item in updated["custom_apis"] if item["id"] != profile_id
    ]
    if updated["active_provider"] == profile_id:
        updated["active_provider"] = "ollama"
    return normalize_settings(updated)


def mask_secret(value: str) -> str:
    """Return a redacted preview of an API key for safe logging/display."""
    cleaned = value.strip()
    if not cleaned:
        return "(not set)"
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"
