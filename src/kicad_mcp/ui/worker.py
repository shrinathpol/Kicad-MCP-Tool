from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QThread, Signal

from ..embedded_engine import EmbeddedKiCadEngine


class EngineWorker(QThread):
    """Runs EmbeddedKiCadEngine turns off the Qt GUI thread so animations stay at 60 FPS."""

    token_received = Signal(str)
    tool_event = Signal(dict)
    approval_requested = Signal(str, dict)
    finished_reply = Signal(dict)
    failed = Signal(str)

    def __init__(self, engine: EmbeddedKiCadEngine, prompt: str) -> None:
        super().__init__()
        self.engine = engine
        self.prompt = prompt
        self._approval_event = threading.Event()
        self._approval_result = False

    def resolve_approval(self, approved: bool) -> None:
        self._approval_result = bool(approved)
        self._approval_event.set()

    def _confirm_mutating_tool(self, tool_name: str, args: dict[str, Any]) -> bool:
        self._approval_event.clear()
        self._approval_result = False
        self.approval_requested.emit(tool_name, args)
        self._approval_event.wait(timeout=300.0)
        return self._approval_result

    def run(self) -> None:
        prev_cb = self.engine.confirm_mutating_tool
        if prev_cb is not None:
            self.engine.confirm_mutating_tool = self._confirm_mutating_tool
        try:
            result = self.engine.send(
                self.prompt,
                on_tool_event=lambda ev: self.tool_event.emit(ev),
                on_token=lambda tok: self.token_received.emit(tok),
            )
            self.finished_reply.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.engine.confirm_mutating_tool = prev_cb
