from __future__ import annotations

import argparse
import inspect
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import anyio

from . import server as kicad_server

DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "kicad-offline"

MUTATING_TOOLS: frozenset[str] = frozenset(
    {
        "create_project",
        "set_board_constraints",
        "add_component",
        "connect_component_pins",
        "attach_power_symbol",
        "mark_pin_no_connect",
        "label_component_pin",
        "add_net_label",
        "auto_fix_schematic",
        "auto_size_board_outline",
        "export_bom",
        "place_footprint",
        "export_manufacturing_files",
    }
)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_ollama_host(host: str, allow_remote: bool = False) -> str:
    """Validate an Ollama base URL and enforce localhost-only access by default."""
    cleaned = host.strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(
            f"Invalid Ollama host URL '{host}'. Expected http:// or https:// with a hostname."
        )
    if not allow_remote and parsed.hostname.lower() not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-local Ollama host '{parsed.hostname}' without allow_remote=True."
        )
    return cleaned


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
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
            f"Ollama HTTP {exc.code} from {url}: {body or exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not connect to Ollama at {url}: {exc.reason}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON response from Ollama at {url}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Unexpected non-object JSON response from {url}.")
    return parsed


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


def build_ollama_tool_schemas() -> list[dict[str, Any]]:
    """Build Ollama function-calling tool schemas from all registered MCP tools."""
    schemas: list[dict[str, Any]] = []
    for tool in _list_mcp_tools():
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
    """Stateful local Ollama chat session with KiCad MCP tool-calling support."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_OLLAMA_HOST,
        allow_remote: bool = False,
        max_tool_rounds: int = 6,
        confirm_mutating_tool: Callable[[str, dict[str, Any]], bool] | None = None,
        timeout: float = 120.0,
        num_ctx: int = 8192,
    ) -> None:
        if not model.strip():
            raise ValueError("model must not be empty.")
        if max_tool_rounds < 1:
            raise ValueError("max_tool_rounds must be at least 1.")
        self.model = model.strip()
        self.host = validate_ollama_host(host, allow_remote=allow_remote)
        self.allow_remote = allow_remote
        self.max_tool_rounds = max_tool_rounds
        self.confirm_mutating_tool = confirm_mutating_tool
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.tools = build_ollama_tool_schemas()
        self.system_prompt = (
            kicad_server.mcp.instructions
            or "You are a KiCad design assistant."
        )
        self.messages: list[dict[str, Any]] = []
        self.reset()

    def reset(self) -> None:
        """Reset conversation history while keeping the KiCad system instructions."""
        self.messages = [{"role": "system", "content": self.system_prompt}]

    def send(
        self,
        user_message: str,
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Send a user message, execute approved tool calls, and return the final reply."""
        self.messages.append({"role": "user", "content": user_message})
        executed_calls: list[dict[str, Any]] = []
        last_reply = ""

        for _ in range(self.max_tool_rounds):
            response = _http_json(
                f"{self.host}/api/chat",
                payload={
                    "model": self.model,
                    "messages": self.messages,
                    "tools": self.tools,
                    "options": {"num_ctx": self.num_ctx},
                    "stream": False,
                },
                timeout=self.timeout,
            )
            assistant_message = response.get("message")
            if not isinstance(assistant_message, dict):
                raise RuntimeError("Ollama /api/chat response did not include a message object.")

            self.messages.append(assistant_message)
            last_reply = str(assistant_message.get("content") or "")
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                return {
                    "reply": last_reply,
                    "tool_calls": executed_calls,
                    "model": self.model,
                }

            for call in tool_calls:
                func_spec = call.get("function") if isinstance(call, dict) else None
                if not isinstance(func_spec, dict):
                    continue
                tool_name = str(func_spec.get("name") or "")
                raw_args = func_spec.get("arguments")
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
                executed_calls.append(event)
                if on_tool_event is not None:
                    on_tool_event(event)

                self.messages.append(
                    {
                        "role": "tool",
                        "tool_name": tool_name,
                        "content": json.dumps(outcome, default=str),
                    }
                )

        if not last_reply:
            last_reply = (
                "Reached maximum tool rounds without a final assistant text response."
            )
        return {
            "reply": last_reply,
            "tool_calls": executed_calls,
            "model": self.model,
        }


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
    )

    def _log_tool(event: dict[str, Any]) -> None:
        status = "OK" if event["outcome"].get("ok") else "ERROR"
        print(f"[tool:{event['name']}] {status}", file=sys.stderr)

    if args.prompt is not None:
        result = session.send(args.prompt, on_tool_event=_log_tool)
        print(result["reply"])
        return

    print(f"KiCad MCP Ollama Chat (model={session.model}, host={session.host})")
    print("Commands: /models, /model <name>, /tools, /clear, /quit")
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
        if line == "/tools":
            for schema in session.tools:
                print(f"- {schema['function']['name']}")
            continue

        result = session.send(line, on_tool_event=_log_tool)
        print(f"\nAssistant> {result['reply']}")


if __name__ == "__main__":
    main()
