from __future__ import annotations

import argparse
import inspect
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Collection

import anyio

from . import server as kicad_server
from .agent_router import (
    PHASE_SPECS,
    VALID_PHASE_MODES,
    PhaseName,
    build_phase_system_prompt,
    resolve_phase,
)

DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "kicad-offline"

MUTATING_TOOLS: frozenset[str] = frozenset(
    {
        "create_project",
        "set_board_constraints",
        "apply_fab_profile",
        "add_component",
        "connect_component_pins",
        "attach_power_symbol",
        "mark_pin_no_connect",
        "label_component_pin",
        "add_net_label",
        "create_hierarchical_sheet",
        "auto_fix_schematic",
        "auto_size_board_outline",
        "export_bom",
        "place_footprint",
        "generate_custom_symbol",
        "generate_ipc7351_footprint",
        "move_footprint_live",
        "optimize_placement",
        "add_copper_zone_and_stitching",
        "refill_live_zones",
        "run_local_autorouter",
        "export_manufacturing_files",
    }
)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def is_loopback_url(host: str) -> bool:
    """Return True if the URL points to a loopback/localhost address."""
    parsed = urllib.parse.urlparse(host.strip())
    return bool(parsed.hostname and parsed.hostname.lower() in _LOOPBACK_HOSTS)


def validate_ollama_host(host: str, allow_remote: bool = False) -> str:
    """Validate an API base URL and enforce localhost-only access by default."""
    cleaned = host.strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(
            f"Invalid API host URL '{host}'. Expected http:// or https:// with a hostname."
        )
    if not allow_remote and parsed.hostname.lower() not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-local API host '{parsed.hostname}' while offline mode is active. "
            "Enable 'Allow Online / External APIs' in Settings (or pass allow_remote=True)."
        )
    return cleaned


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 120.0,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"API HTTP {exc.code} from {url}: {body or exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not connect to API at {url}: {exc.reason}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON response from API at {url}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Unexpected non-object JSON response from {url}.")
    return parsed


def test_provider_connection(
    *,
    api_type: str,
    base_url: str,
    api_key: str = "",
    allow_remote: bool = False,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Verify connectivity to an Ollama, OpenAI-compatible, or Anthropic endpoint."""
    normalized_type = api_type.strip().lower()
    cleaned_url = validate_ollama_host(base_url, allow_remote=allow_remote)

    if normalized_type == "ollama":
        models = list_ollama_models(host=cleaned_url, allow_remote=allow_remote, timeout=timeout)
        names = [str(item.get("name") or "") for item in models if item.get("name")]
        return {
            "ok": True,
            "api_type": "ollama",
            "base_url": cleaned_url,
            "models": names,
            "detail": f"Connected to Ollama ({len(names)} local models).",
        }

    if normalized_type == "openai_compatible":
        headers: dict[str, str] = {}
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        data = _http_json(
            f"{cleaned_url}/models",
            timeout=timeout,
            extra_headers=headers,
        )
        entries = data.get("data") if isinstance(data.get("data"), list) else []
        names = [str(item.get("id") or "") for item in entries if isinstance(item, dict) and item.get("id")]
        return {
            "ok": True,
            "api_type": "openai_compatible",
            "base_url": cleaned_url,
            "models": names[:100],
            "detail": f"Connected to OpenAI-compatible API ({len(names)} models reported).",
        }

    if normalized_type == "anthropic":
        if not api_key.strip():
            raise ValueError("Anthropic API key is required.")
        headers = {
            "x-api-key": api_key.strip(),
            "anthropic-version": "2023-06-01",
        }
        data = _http_json(
            f"{cleaned_url}/models",
            timeout=timeout,
            extra_headers=headers,
        )
        entries = data.get("data") if isinstance(data.get("data"), list) else []
        names = [str(item.get("id") or "") for item in entries if isinstance(item, dict) and item.get("id")]
        return {
            "ok": True,
            "api_type": "anthropic",
            "base_url": cleaned_url,
            "models": names[:100],
            "detail": f"Connected to Anthropic API ({len(names)} models reported).",
        }

    raise ValueError(f"Unsupported api_type '{api_type}'.")


def list_ollama_models(
    host: str = DEFAULT_OLLAMA_HOST,
    allow_remote: bool = False,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    """Return installed models reported by the Ollama /api/tags endpoint."""
    base_url = validate_ollama_host(host, allow_remote=allow_remote)
    data = _http_json(f"{base_url}/api/tags", timeout=timeout)
    models = data.get("models", [])
    return models if isinstance(models, list) else []


def _list_mcp_tools() -> list[Any]:
    return list(anyio.run(kicad_server.mcp.list_tools))


def build_ollama_tool_schemas(
    tool_names: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Build Ollama function-calling tool schemas from registered MCP tools.

    When ``tool_names`` is provided, only tools whose names are in that set are
    included to reduce prompt/KV-cache overhead on 4 GB VRAM GPUs.
    """
    allowed = set(tool_names) if tool_names is not None else None
    schemas: list[dict[str, Any]] = []
    for tool in _list_mcp_tools():
        if allowed is not None and tool.name not in allowed:
            continue
        parameters = getattr(tool, "inputSchema", None) or {
            "type": "object",
            "properties": {},
        }
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": getattr(tool, "description", "") or "",
                    "parameters": parameters,
                },
            }
        )
    return schemas


def _coerce_tool_arguments(arguments: Any) -> dict[str, Any]:
    if arguments is None:
        return {}
    if isinstance(arguments, str):
        stripped = arguments.strip()
        if not stripped:
            return {}
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError("Tool arguments JSON must decode to an object.")
        return parsed
    if isinstance(arguments, dict):
        return dict(arguments)
    raise ValueError(f"Unsupported tool arguments type: {type(arguments).__name__}")


def dispatch_tool_call(name: str, arguments: Any) -> dict[str, Any]:
    """Execute a registered KiCad MCP tool and return a structured JSON-safe result."""
    registered_names = {tool.name for tool in _list_mcp_tools()}
    if name not in registered_names:
        return {"ok": False, "error": f"Unknown KiCad MCP tool: {name}"}

    func = getattr(kicad_server, name, None)
    if func is None or not callable(func):
        return {"ok": False, "error": f"Tool '{name}' is not callable on server."}

    try:
        parsed_args = _coerce_tool_arguments(arguments)
        sig = inspect.signature(func)
        if not sig.parameters:
            parsed_args = {}
        result = func(**parsed_args)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    return {"ok": True, "result": result}


class OllamaChatSession:
    """Stateful chat session supporting local Ollama and opt-in OpenAI/Anthropic APIs."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_OLLAMA_HOST,
        allow_remote: bool = False,
        max_tool_rounds: int = 6,
        confirm_mutating_tool: Callable[[str, dict[str, Any]], bool] | None = None,
        timeout: float = 120.0,
        num_ctx: int = 8192,
        phase_mode: str = "auto",
        think: bool | None = None,
        api_type: str = "ollama",
        api_key: str = "",
        provider_name: str = "ollama",
    ) -> None:
        if not model.strip():
            raise ValueError("model must not be empty.")
        if max_tool_rounds < 1:
            raise ValueError("max_tool_rounds must be at least 1.")
        normalized_mode = phase_mode.strip().lower()
        if normalized_mode not in VALID_PHASE_MODES:
            raise ValueError(
                f"Invalid phase_mode '{phase_mode}'. Expected one of: {', '.join(VALID_PHASE_MODES)}."
            )
        normalized_api = api_type.strip().lower()
        if normalized_api not in {"ollama", "openai_compatible", "anthropic"}:
            raise ValueError(
                f"Unsupported api_type '{api_type}'. Expected ollama, openai_compatible, or anthropic."
            )
        self.model = model.strip()
        self.host = validate_ollama_host(host, allow_remote=allow_remote)
        self.allow_remote = allow_remote
        self.api_type = normalized_api
        self.api_key = api_key
        self.provider_name = provider_name.strip() or normalized_api
        self.max_tool_rounds = max_tool_rounds
        self.confirm_mutating_tool = confirm_mutating_tool
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.phase_mode = normalized_mode
        self.think = think
        self._last_phase: PhaseName = (
            normalized_mode if normalized_mode in PHASE_SPECS else "architect"  # type: ignore[assignment]
        )
        self.active_phase: str = (
            "all" if normalized_mode == "all" else self._last_phase
        )
        self.all_tools = build_ollama_tool_schemas()
        self.base_system_prompt = (
            kicad_server.mcp.instructions
            or "You are a KiCad design assistant."
        )
        self.tools = self._select_tools_for_phase(self.active_phase)
        self.system_prompt = build_phase_system_prompt(
            self.base_system_prompt,
            self.active_phase,  # type: ignore[arg-type]
        )
        self.messages: list[dict[str, Any]] = []
        self.reset()

    def configure_provider(
        self,
        *,
        provider_name: str,
        api_type: str,
        base_url: str,
        model: str,
        api_key: str = "",
        allow_remote: bool = False,
        num_ctx: int | None = None,
        think: bool | None = None,
        phase_mode: str | None = None,
    ) -> None:
        """Hot-swap the active LLM provider, endpoint, credentials, and runtime options."""
        normalized_api = api_type.strip().lower()
        if normalized_api not in {"ollama", "openai_compatible", "anthropic"}:
            raise ValueError(f"Unsupported api_type '{api_type}'.")
        cleaned_model = model.strip()
        if not cleaned_model:
            raise ValueError("model must not be empty.")
        validated_host = validate_ollama_host(base_url, allow_remote=allow_remote)

        provider_changed = (
            self.api_type != normalized_api
            or self.host != validated_host
            or self.provider_name != provider_name.strip()
        )
        self.provider_name = provider_name.strip() or normalized_api
        self.api_type = normalized_api
        self.host = validated_host
        self.model = cleaned_model
        self.api_key = api_key
        self.allow_remote = allow_remote
        if num_ctx is not None:
            self.num_ctx = max(1024, int(num_ctx))
        self.think = think
        if phase_mode is not None:
            self.set_phase_mode(phase_mode)
        if provider_changed:
            self.reset()

    def _select_tools_for_phase(self, phase: str) -> list[dict[str, Any]]:
        if phase == "all" or phase not in PHASE_SPECS:
            return list(self.all_tools)
        allowed = PHASE_SPECS[phase].tools  # type: ignore[index]
        filtered = [
            schema
            for schema in self.all_tools
            if schema.get("function", {}).get("name") in allowed
        ]
        return filtered or list(self.all_tools)

    def set_phase_mode(self, phase_mode: str) -> str:
        """Update the router mode ('auto', 'architect', 'schematic', 'layout', 'verify', 'all')."""
        normalized = phase_mode.strip().lower()
        if normalized not in VALID_PHASE_MODES:
            raise ValueError(
                f"Invalid phase_mode '{phase_mode}'. Expected one of: {', '.join(VALID_PHASE_MODES)}."
            )
        self.phase_mode = normalized
        if normalized == "all":
            self.active_phase = "all"
        elif normalized in PHASE_SPECS:
            self._last_phase = normalized  # type: ignore[assignment]
            self.active_phase = normalized
        self.tools = self._select_tools_for_phase(self.active_phase)
        self.system_prompt = build_phase_system_prompt(
            self.base_system_prompt,
            self.active_phase,  # type: ignore[arg-type]
        )
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0]["content"] = self.system_prompt
        return self.phase_mode

    def reset(self) -> None:
        """Reset conversation history while keeping the KiCad system instructions."""
        if self.phase_mode == "auto":
            self._last_phase = "architect"
            self.active_phase = "architect"
        elif self.phase_mode == "all":
            self.active_phase = "all"
        else:
            self._last_phase = self.phase_mode  # type: ignore[assignment]
            self.active_phase = self.phase_mode
        self.tools = self._select_tools_for_phase(self.active_phase)
        self.system_prompt = build_phase_system_prompt(
            self.base_system_prompt,
            self.active_phase,  # type: ignore[arg-type]
        )
        self.messages = [{"role": "system", "content": self.system_prompt}]

    def _execute_tool_call(
        self,
        tool_name: str,
        raw_args: Any,
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        try:
            args_dict = _coerce_tool_arguments(raw_args)
        except Exception as exc:
            args_dict = {}
            outcome: dict[str, Any] = {
                "ok": False,
                "error": f"Invalid arguments for '{tool_name}': {exc}",
            }
        else:
            if (
                tool_name in MUTATING_TOOLS
                and self.confirm_mutating_tool is not None
                and not self.confirm_mutating_tool(tool_name, args_dict)
            ):
                outcome = {
                    "ok": False,
                    "declined": True,
                    "error": f"User declined execution of mutating tool '{tool_name}'.",
                }
            else:
                outcome = dispatch_tool_call(tool_name, args_dict)

        event = {
            "name": tool_name,
            "arguments": args_dict,
            "outcome": outcome,
        }
        if on_tool_event is not None:
            on_tool_event(event)
        return event

    def _build_result(
        self,
        reply: str,
        executed_calls: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "reply": reply,
            "tool_calls": executed_calls,
            "model": self.model,
            "provider": self.provider_name,
            "api_type": self.api_type,
            "phase": self.active_phase,
            "active_tool_count": len(self.tools),
            "total_tool_count": len(self.all_tools),
        }

    def _send_openai_compatible(
        self,
        executed_calls: list[dict[str, Any]],
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if self.api_key.strip():
            headers["Authorization"] = f"Bearer {self.api_key.strip()}"
        last_reply = ""

        for _ in range(self.max_tool_rounds):
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": self.messages,
                "tools": self.tools,
                "tool_choice": "auto",
            }
            response = _http_json(
                f"{self.host}/chat/completions",
                payload=payload,
                timeout=self.timeout,
                extra_headers=headers,
            )
            choices = response.get("choices")
            if not isinstance(choices, list) or not choices:
                raise RuntimeError("OpenAI-compatible response did not include any choices.")
            assistant_message = choices[0].get("message")
            if not isinstance(assistant_message, dict):
                raise RuntimeError("OpenAI-compatible choice did not include a message object.")

            self.messages.append(assistant_message)
            last_reply = str(assistant_message.get("content") or "")
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                return self._build_result(last_reply, executed_calls)

            for idx, call in enumerate(tool_calls):
                func_spec = call.get("function") if isinstance(call, dict) else None
                if not isinstance(func_spec, dict):
                    continue
                tool_name = str(func_spec.get("name") or "")
                call_id = str(call.get("id") or f"call_{idx}")
                event = self._execute_tool_call(
                    tool_name,
                    func_spec.get("arguments"),
                    on_tool_event=on_tool_event,
                )
                executed_calls.append(event)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": json.dumps(event["outcome"], default=str),
                    }
                )

        if not last_reply:
            last_reply = "Reached maximum tool rounds without a final assistant text response."
        return self._build_result(last_reply, executed_calls)

    def _send_anthropic(
        self,
        executed_calls: list[dict[str, Any]],
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if not self.api_key.strip():
            raise ValueError("Anthropic API key is required in Settings.")
        headers = {
            "x-api-key": self.api_key.strip(),
            "anthropic-version": "2023-06-01",
        }
        anthropic_tools = [
            {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "input_schema": t["function"].get(
                    "parameters", {"type": "object", "properties": {}}
                ),
            }
            for t in self.tools
        ]
        last_reply = ""

        for _ in range(self.max_tool_rounds):
            non_system = [m for m in self.messages if m.get("role") != "system"]
            payload: dict[str, Any] = {
                "model": self.model,
                "system": self.system_prompt,
                "messages": non_system,
                "tools": anthropic_tools,
                "max_tokens": 4096,
            }
            response = _http_json(
                f"{self.host}/messages",
                payload=payload,
                timeout=self.timeout,
                extra_headers=headers,
            )
            content_blocks = response.get("content")
            if not isinstance(content_blocks, list):
                raise RuntimeError("Anthropic /messages response did not include content blocks.")

            self.messages.append({"role": "assistant", "content": content_blocks})
            text_parts = [
                str(block.get("text") or "")
                for block in content_blocks
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            last_reply = "\n".join(part for part in text_parts if part).strip()
            tool_uses = [
                block
                for block in content_blocks
                if isinstance(block, dict) and block.get("type") == "tool_use"
            ]
            if not tool_uses:
                return self._build_result(last_reply, executed_calls)

            tool_results: list[dict[str, Any]] = []
            for block in tool_uses:
                tool_name = str(block.get("name") or "")
                call_id = str(block.get("id") or "")
                event = self._execute_tool_call(
                    tool_name,
                    block.get("input"),
                    on_tool_event=on_tool_event,
                )
                executed_calls.append(event)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call_id,
                        "content": json.dumps(event["outcome"], default=str),
                    }
                )
            self.messages.append({"role": "user", "content": tool_results})

        if not last_reply:
            last_reply = "Reached maximum tool rounds without a final assistant text response."
        return self._build_result(last_reply, executed_calls)

    @staticmethod
    def _truncate_tool_content(outcome: dict[str, Any], max_chars: int = 3200) -> str:
        raw = json.dumps(outcome, default=str)
        if len(raw) <= max_chars:
            return raw
        return raw[:max_chars] + '... [truncated to fit local model context]'

    def _trim_history_to_budget(self, max_total_chars: int = 18000) -> None:
        while len(self.messages) > 3:
            total = sum(len(str(m.get("content") or "")) for m in self.messages)
            if total <= max_total_chars:
                break
            del self.messages[1]

    def send(
        self,
        user_message: str,
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Send a user message, execute approved tool calls, and return the final reply."""
        validate_ollama_host(self.host, allow_remote=self.allow_remote)
        resolved = resolve_phase(
            self.phase_mode,
            user_message,
            current_phase=self._last_phase,
        )
        self.active_phase = resolved
        if resolved in PHASE_SPECS:
            self._last_phase = resolved  # type: ignore[assignment]
        self.tools = self._select_tools_for_phase(resolved)
        self.system_prompt = build_phase_system_prompt(
            self.base_system_prompt,
            resolved,
        )
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0]["content"] = self.system_prompt

        self.messages.append({"role": "user", "content": user_message})
        self._trim_history_to_budget()
        executed_calls: list[dict[str, Any]] = []

        if self.api_type == "openai_compatible":
            return self._send_openai_compatible(executed_calls, on_tool_event=on_tool_event)
        if self.api_type == "anthropic":
            return self._send_anthropic(executed_calls, on_tool_event=on_tool_event)

        last_reply = ""
        for _ in range(self.max_tool_rounds):
            chat_payload: dict[str, Any] = {
                "model": self.model,
                "messages": self.messages,
                "tools": self.tools,
                "options": {"num_ctx": self.num_ctx},
                "stream": False,
            }
            if self.think is not None:
                chat_payload["think"] = self.think
            response = _http_json(
                f"{self.host}/api/chat",
                payload=chat_payload,
                timeout=self.timeout,
            )
            assistant_message = response.get("message")
            if not isinstance(assistant_message, dict):
                raise RuntimeError("Ollama /api/chat response did not include a message object.")

            self.messages.append(assistant_message)
            last_reply = str(assistant_message.get("content") or "")
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                return self._build_result(last_reply, executed_calls)

            for call in tool_calls:
                func_spec = call.get("function") if isinstance(call, dict) else None
                if not isinstance(func_spec, dict):
                    continue
                tool_name = str(func_spec.get("name") or "")
                event = self._execute_tool_call(
                    tool_name,
                    func_spec.get("arguments"),
                    on_tool_event=on_tool_event,
                )
                executed_calls.append(event)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_name": tool_name,
                        "content": self._truncate_tool_content(event["outcome"]),
                    }
                )

        if not last_reply:
            last_reply = (
                "Reached maximum tool rounds without a final assistant text response."
            )
        return self._build_result(last_reply, executed_calls)


def _cli_confirm_mutating_tool(tool_name: str, arguments: dict[str, Any]) -> bool:
    formatted = json.dumps(arguments, indent=2, default=str)
    print(f"\n[Confirm file-modifying tool: {tool_name}]\n{formatted}", flush=True)
    try:
        answer = input("Approve execution? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def _print_models(host: str, allow_remote: bool) -> None:
    models = list_ollama_models(host=host, allow_remote=allow_remote)
    if not models:
        print(f"No Ollama models found at {host}.")
        return
    for entry in models:
        name = entry.get("name", "<unknown>")
        size_mb = (entry.get("size") or 0) / (1024 * 1024)
        print(f"- {name} ({size_mb:.0f} MB)")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Local offline Ollama chat bridge for KiCad MCP tools."
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model name.")
    parser.add_argument(
        "--host",
        default=DEFAULT_OLLAMA_HOST,
        help="Ollama server URL (loopback only unless --allow-remote-host is set).",
    )
    parser.add_argument(
        "--allow-remote-host",
        action="store_true",
        help="Explicitly allow connecting to a non-localhost Ollama server.",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="List available Ollama models and exit.",
    )
    parser.add_argument(
        "--prompt",
        help="Run a single prompt non-interactively and print the response.",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Execute mutating KiCad tools without prompting for confirmation.",
    )
    parser.add_argument(
        "--phase",
        default="auto",
        choices=VALID_PHASE_MODES,
        help="Tool-filtered agent phase mode (default: auto).",
    )
    parser.add_argument(
        "--no-think",
        action="store_true",
        help="Disable reasoning/thinking traces on models that support think=false (e.g. qwen3.5).",
    )
    args = parser.parse_args(argv)

    if args.list_models:
        _print_models(args.host, args.allow_remote_host)
        return

    confirm_cb = None if args.auto_approve else _cli_confirm_mutating_tool
    session = OllamaChatSession(
        model=args.model,
        host=args.host,
        allow_remote=args.allow_remote_host,
        confirm_mutating_tool=confirm_cb,
        phase_mode=args.phase,
        think=False if args.no_think else None,
    )

    def _log_tool(event: dict[str, Any]) -> None:
        status = "OK" if event["outcome"].get("ok") else "ERROR"
        print(f"[tool:{event['name']}] {status}", file=sys.stderr)

    if args.prompt is not None:
        result = session.send(args.prompt, on_tool_event=_log_tool)
        print(result["reply"])
        return

    print(
        f"KiCad MCP Ollama Chat (model={session.model}, phase={session.phase_mode}, host={session.host})"
    )
    print("Commands: /models, /model <name>, /phase <auto|architect|schematic|layout|verify|all>, /tools, /clear, /quit")
    while True:
        try:
            line = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line == "/quit":
            break
        if line == "/clear":
            session.reset()
            print("Conversation cleared.")
            continue
        if line == "/models":
            _print_models(session.host, session.allow_remote)
            continue
        if line.startswith("/model "):
            new_model = line.removeprefix("/model ").strip()
            if new_model:
                session.model = new_model
                print(f"Switched model to {session.model}.")
            continue
        if line == "/phase":
            print(
                f"Phase mode: {session.phase_mode} "
                f"(active={session.active_phase}, tools={len(session.tools)}/{len(session.all_tools)})"
            )
            continue
        if line.startswith("/phase "):
            new_phase = line.removeprefix("/phase ").strip()
            try:
                session.set_phase_mode(new_phase)
                print(
                    f"Switched phase mode to {session.phase_mode} "
                    f"(active={session.active_phase}, tools={len(session.tools)}/{len(session.all_tools)})."
                )
            except ValueError as exc:
                print(str(exc))
            continue
        if line == "/tools":
            print(
                f"Active phase '{session.active_phase}' "
                f"({len(session.tools)}/{len(session.all_tools)} tools):"
            )
            for schema in session.tools:
                print(f"- {schema['function']['name']}")
            continue

        result = session.send(line, on_tool_event=_log_tool)
        print(
            f"\nAssistant [{result['phase']} | {result['active_tool_count']}/{result['total_tool_count']} tools]> "
            f"{result['reply']}"
        )


if __name__ == "__main__":
    main()
