from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

# Enforce offline-first environment before importing any ML helpers
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from . import server as kicad_server
from .agent_router import (
    PHASE_SPECS,
    VALID_PHASE_MODES,
    PhaseName,
    build_phase_system_prompt,
    resolve_phase,
)
from .ollama_chat import (
    MUTATING_TOOLS,
    OllamaChatSession,
    build_ollama_tool_schemas,
)

try:
    import llama_cpp  # type: ignore[import-not-found]

    LLAMA_CPP_AVAILABLE = True
except ImportError:
    llama_cpp = None  # type: ignore[assignment]
    LLAMA_CPP_AVAILABLE = False

_GGML_TYPE_Q8_0 = 8


def resource_root() -> Path:
    """Resolve bundled resources via sys._MEIPASS (frozen EXE) or repo root (dev mode)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parents[2]


def discover_local_gguf_models() -> list[Path]:
    """Locate bundled or user-supplied local .gguf models for in-process execution."""
    found: list[Path] = []
    for base in (resource_root() / "models", Path.cwd() / "models"):
        if base.is_dir():
            for candidate in sorted(base.glob("*.gguf")):
                if "lora" in candidate.name.lower():
                    continue
                if candidate not in found:
                    found.append(candidate)
    return found


def unwrap_tool_callable(tool_name: str) -> Callable[..., Any]:
    """Import and unwrap a registered FastMCP tool function directly in Python."""
    raw = getattr(kicad_server, tool_name, None)
    if raw is None:
        raise KeyError(f"Unknown KiCad tool: {tool_name}")
    fn = getattr(raw, "fn", raw)
    if not callable(fn):
        raise TypeError(f"KiCad tool '{tool_name}' is not callable.")
    return fn


def invoke_direct_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a KiCad tool directly in-process, stripping unexpected kwargs for small-model resilience."""
    try:
        fn = unwrap_tool_callable(tool_name)
        sig = inspect.signature(fn)
        raw_args = dict(arguments or {})
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if not sig.parameters:
            filtered = {}
        elif has_var_kw:
            filtered = raw_args
        else:
            filtered = {k: v for k, v in raw_args.items() if k in sig.parameters}
        result = fn(**filtered)
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


class EmbeddedKiCadEngine:
    """In-process llama-cpp-python GGUF engine with 4 GB VRAM protection & idle unload.

    Falls back cleanly to ``OllamaChatSession`` if ``llama-cpp-python`` or a
    standalone ``.gguf`` model is not yet available on the machine.
    """

    def __init__(
        self,
        *,
        gguf_path: str | Path | None = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = 24,
        idle_unload_seconds: float = 300.0,
        phase_mode: str = "auto",
        confirm_mutating_tool: Callable[[str, dict[str, Any]], bool] | None = None,
        fallback_model: str = "kicad-offline",
    ) -> None:
        self.gguf_path = Path(gguf_path).expanduser() if gguf_path else None
        if self.gguf_path is None:
            models = discover_local_gguf_models()
            self.gguf_path = models[0] if models else None
        self.n_ctx = max(1024, int(n_ctx))
        self.n_gpu_layers = int(n_gpu_layers)
        self.idle_unload_seconds = max(30.0, float(idle_unload_seconds))
        self.phase_mode = phase_mode if phase_mode in VALID_PHASE_MODES else "auto"
        self.confirm_mutating_tool = confirm_mutating_tool
        self.fallback_model = fallback_model

        self._lock = threading.RLock()
        self._llm: Any = None
        self._last_used = 0.0
        self._idle_timer: threading.Timer | None = None
        self._last_phase: PhaseName = "architect"
        self.active_phase: str = "architect"
        self.all_tools = build_ollama_tool_schemas()
        self.base_system_prompt = (
            kicad_server.mcp.instructions or "You are a KiCad 10 design assistant."
        )
        self.messages: list[dict[str, Any]] = []
        self._fallback_session: OllamaChatSession | None = None
        self.reset()

    @property
    def is_inprocess_ready(self) -> bool:
        return bool(LLAMA_CPP_AVAILABLE and self.gguf_path and self.gguf_path.is_file())

    @property
    def is_model_loaded(self) -> bool:
        return self._llm is not None

    def set_phase_mode(self, mode: str) -> str:
        norm = mode.strip().lower()
        if norm not in VALID_PHASE_MODES:
            raise ValueError(f"Invalid phase mode: {mode}")
        self.phase_mode = norm
        if self._fallback_session is not None:
            self._fallback_session.set_phase_mode(norm)
        return norm

    def reset(self) -> None:
        self._last_phase = "architect"
        self.active_phase = "architect" if self.phase_mode == "auto" else self.phase_mode
        self.messages = [
            {
                "role": "system",
                "content": build_phase_system_prompt(self.base_system_prompt, self.active_phase),  # type: ignore[arg-type]
            }
        ]
        if self._fallback_session is not None:
            self._fallback_session.reset()

    def _schedule_idle_unload(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        self._idle_timer = threading.Timer(self.idle_unload_seconds, self._unload_if_idle)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _unload_if_idle(self) -> None:
        with self._lock:
            if self._llm is not None and (time.monotonic() - self._last_used) >= self.idle_unload_seconds:
                self.close()

    def _ensure_loaded_locked(self) -> Any:
        if self._llm is not None:
            self._last_used = time.monotonic()
            return self._llm
        if not self.is_inprocess_ready or llama_cpp is None or self.gguf_path is None:
            raise RuntimeError("In-process llama-cpp-python or local GGUF model is unavailable.")
        self._llm = llama_cpp.Llama(
            model_path=str(self.gguf_path),
            n_ctx=self.n_ctx,
            n_gpu_layers=self.n_gpu_layers,
            flash_attn=True,
            type_k=_GGML_TYPE_Q8_0,
            type_v=_GGML_TYPE_Q8_0,
            use_mmap=True,
            chat_format="chatml-function-calling",
            verbose=False,
        )
        self._last_used = time.monotonic()
        self._schedule_idle_unload()
        return self._llm

    def close(self) -> None:
        """Release CUDA/Vulkan VRAM immediately."""
        with self._lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            if self._llm is not None:
                try:
                    self._llm.close()
                except Exception:
                    pass
                self._llm = None

    def _select_tools(self, phase: str) -> list[dict[str, Any]]:
        if phase == "all" or phase not in PHASE_SPECS:
            return list(self.all_tools)
        allowed = PHASE_SPECS[phase].tools  # type: ignore[index]
        return [t for t in self.all_tools if t["function"]["name"] in allowed] or list(self.all_tools)

    def send(
        self,
        user_message: str,
        *,
        on_tool_event: Callable[[dict[str, Any]], None] | None = None,
        on_token: Callable[[str], None] | None = None,
        max_tool_rounds: int = 6,
    ) -> dict[str, Any]:
        """Run a phase-routed turn via in-process llama.cpp (or fallback local Ollama)."""
        if not self.is_inprocess_ready:
            if self._fallback_session is None:
                self._fallback_session = OllamaChatSession(
                    model=self.fallback_model,
                    num_ctx=max(8192, self.n_ctx),
                    phase_mode=self.phase_mode,
                    think=False,
                    confirm_mutating_tool=self.confirm_mutating_tool,
                )
            else:
                self._fallback_session.confirm_mutating_tool = self.confirm_mutating_tool
            res = self._fallback_session.send(user_message, on_tool_event=on_tool_event)
            if on_token and res.get("reply"):
                on_token(res["reply"])
            res["backend"] = "ollama_fallback"
            return res

        resolved = resolve_phase(self.phase_mode, user_message, current_phase=self._last_phase)
        self.active_phase = resolved
        if resolved in PHASE_SPECS:
            self._last_phase = resolved  # type: ignore[assignment]
        active_tools = self._select_tools(resolved)
        self.messages[0]["content"] = build_phase_system_prompt(self.base_system_prompt, resolved)
        self.messages.append({"role": "user", "content": user_message})

        executed_calls: list[dict[str, Any]] = []
        last_reply = ""

        with self._lock:
            llm = self._ensure_loaded_locked()
            for _ in range(max_tool_rounds):
                resp = llm.create_chat_completion(
                    messages=self.messages,
                    tools=active_tools,
                    tool_choice="auto",
                    temperature=0.1,
                )
                self._last_used = time.monotonic()
                choice = (resp.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                self.messages.append(msg)
                last_reply = str(msg.get("content") or "")
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    if on_token and last_reply:
                        on_token(last_reply)
                    self._schedule_idle_unload()
                    return {
                        "reply": last_reply,
                        "tool_calls": executed_calls,
                        "model": self.gguf_path.name if self.gguf_path else "embedded-gguf",
                        "backend": "embedded_llama_cpp",
                        "phase": self.active_phase,
                        "active_tool_count": len(active_tools),
                        "total_tool_count": len(self.all_tools),
                    }

                for idx, call in enumerate(tool_calls):
                    fn_spec = call.get("function") or {}
                    tname = str(fn_spec.get("name") or "")
                    raw_args = fn_spec.get("arguments")
                    args_dict = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args or {})
                    if (
                        tname in MUTATING_TOOLS
                        and self.confirm_mutating_tool is not None
                        and not self.confirm_mutating_tool(tname, args_dict)
                    ):
                        outcome: dict[str, Any] = {
                            "ok": False,
                            "declined": True,
                            "error": f"User declined execution of '{tname}'.",
                        }
                    else:
                        outcome = invoke_direct_tool(tname, args_dict)

                    event = {"name": tname, "arguments": args_dict, "outcome": outcome}
                    executed_calls.append(event)
                    if on_tool_event is not None:
                        on_tool_event(event)
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or f"call_{idx}"),
                            "name": tname,
                            "content": json.dumps(outcome, default=str),
                        }
                    )

            self._schedule_idle_unload()
            return {
                "reply": last_reply or "Reached maximum tool rounds.",
                "tool_calls": executed_calls,
                "model": self.gguf_path.name if self.gguf_path else "embedded-gguf",
                "backend": "embedded_llama_cpp",
                "phase": self.active_phase,
                "active_tool_count": len(active_tools),
                "total_tool_count": len(self.all_tools),
            }
