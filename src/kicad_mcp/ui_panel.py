from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from .core import workspace_root
from .ollama_chat import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_HOST,
    MUTATING_TOOLS,
    OllamaChatSession,
    dispatch_tool_call,
    list_ollama_models,
)


def is_mutating_tool(tool_name: str) -> bool:
    """Return True if the named MCP tool modifies project files on disk."""
    return tool_name in MUTATING_TOOLS


def format_tool_preview(tool_name: str, arguments: dict[str, Any] | None) -> str:
    """Format a human-readable preview of a tool call for user confirmation."""
    action_type = "Modifies project files" if is_mutating_tool(tool_name) else "Read-only"
    payload = json.dumps(arguments or {}, indent=2, default=str)
    return f"Tool: {tool_name}\nImpact: {action_type}\nArguments:\n{payload}"


def read_activity_events(
    log_path: Path, offset: int = 0
) -> tuple[list[dict[str, Any]], int]:
    """Read newly appended JSONL live activity events from log_path starting at byte offset."""
    if not log_path.is_file():
        return [], offset
    size = log_path.stat().st_size
    if size < offset:
        offset = 0
    if size == offset:
        return [], offset

    events: list[dict[str, Any]] = []
    with log_path.open("rb") as stream:
        stream.seek(offset)
        chunk = stream.read()
        new_offset = stream.tell()

    for raw_line in chunk.decode("utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events, new_offset


_KICAD_PROCESS_NAMES = ("kicad.exe", "eeschema.exe", "pcbnew.exe")
_PID_FILE = Path(tempfile.gettempdir()) / "kicad_mcp_ui.pid"


def parse_kicad_running_from_tasklist(output: str) -> bool:
    """Return True if tasklist output contains any KiCad GUI process."""
    lowered = output.lower()
    return any(proc in lowered for proc in _KICAD_PROCESS_NAMES)


def is_kicad_running() -> bool:
    """Check whether KiCad (kicad, eeschema, or pcbnew) is currently running."""
    if sys.platform != "win32":
        return True
    try:
        completed = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return parse_kicad_running_from_tasklist(completed.stdout)
    except Exception:
        return True


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            completed = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return f'"{pid}"' in completed.stdout
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _acquire_single_instance() -> bool:
    if _PID_FILE.is_file():
        try:
            existing = int(_PID_FILE.read_text(encoding="utf-8").strip())
            if existing != os.getpid() and _is_pid_running(existing):
                return False
        except (ValueError, OSError):
            pass
    try:
        _PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    return True


def compute_dock_geometry(
    screen_w: int,
    screen_h: int,
    width: int,
    height: int,
    margin_x: int = 24,
    margin_y: int = 80,
) -> str:
    """Return a Tk geometry string docked cleanly near the bottom-right corner."""
    x = max(0, int(screen_w) - int(width) - int(margin_x))
    y = max(24, int(screen_h) - int(height) - int(margin_y))
    return f"{int(width)}x{int(height)}+{x}+{y}"


class KiCadAssistantWindow:
    """Floating always-on-top Tkinter assistant panel with mobile-style bubble icon."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_OLLAMA_HOST,
        workspace: str | None = None,
        project_name: str = "",
        start_minimized: bool = True,
        watch_kicad: bool = False,
        exit_on_kicad_close: bool = False,
    ) -> None:
        if workspace:
            os.environ["KICAD_MCP_WORKSPACE"] = str(Path(workspace).expanduser().resolve())

        self.host = host
        self._watch_kicad = watch_kicad
        self._exit_on_kicad_close = exit_on_kicad_close
        self._saw_kicad = False
        self._kicad_visible = not watch_kicad
        self.root = tk.Tk()
        self.root.title("KiCad MCP Assistant (Offline)")
        self._panel_w = 540
        self._panel_h = 680
        self._bubble_size = 72
        self._mode = "hidden"
        self._bubble_pos: tuple[int, int] | None = None

        self.always_on_top_var = tk.BooleanVar(value=True)
        self.confirm_edits_var = tk.BooleanVar(value=True)
        self.model_var = tk.StringVar(value=model)
        self.project_var = tk.StringVar(value=project_name)
        self.workspace_var = tk.StringVar(value=str(workspace_root()))
        self.status_var = tk.StringVar(value="Ready (offline localhost)")

        self._busy = False
        self._activity_offset = 0
        self._last_activity_file: Path | None = None
        self._drag_origin = (0, 0)
        self._drag_moved = False
        self.session = OllamaChatSession(
            model=model,
            host=host,
            confirm_mutating_tool=self._confirm_mutating_tool,
        )

        self.panel_frame = ttk.Frame(self.root)
        self.bubble_frame = tk.Frame(
            self.root,
            bg="#0f4c81",
            highlightbackground="#38bdf8",
            highlightcolor="#38bdf8",
            highlightthickness=3,
            cursor="hand2",
        )
        self._build_ui()
        self._build_bubble()
        self._apply_topmost()
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_bubble)
        self._refresh_models(async_run=True)
        if watch_kicad:
            if is_kicad_running():
                self._saw_kicad = True
                self._kicad_visible = True
                self.hide_to_bubble()
            else:
                self._kicad_visible = False
                self.root.withdraw()
            self.root.after(2000, self._poll_kicad_process)
        elif start_minimized:
            self.hide_to_bubble()
        else:
            self.show_panel()
        self.root.after(250, self._poll_activity_log)

    def _build_ui(self) -> None:
        top_frame = ttk.Frame(self.panel_frame, padding=8)
        top_frame.pack(fill=tk.X)

        ttk.Label(top_frame, text="Model:").pack(side=tk.LEFT)
        self.model_combo = ttk.Combobox(
            top_frame,
            textvariable=self.model_var,
            width=24,
            state="normal",
        )
        self.model_combo.pack(side=tk.LEFT, padx=(4, 4))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_changed)

        ttk.Button(top_frame, text="Refresh", command=lambda: self._refresh_models(True)).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        ttk.Checkbutton(
            top_frame,
            text="Always on top",
            variable=self.always_on_top_var,
            command=self._apply_topmost,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            top_frame,
            text="Confirm edits",
            variable=self.confirm_edits_var,
        ).pack(side=tk.LEFT)

        proj_frame = ttk.Frame(self.panel_frame, padding=(8, 0, 8, 6))
        proj_frame.pack(fill=tk.X)
        ttk.Label(proj_frame, text="Workspace:").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(
            proj_frame,
            textvariable=self.workspace_var,
            state="readonly",
        ).grid(row=0, column=1, sticky=tk.EW, padx=(4, 8))
        ttk.Label(proj_frame, text="Project:").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(proj_frame, textvariable=self.project_var, width=18).grid(
            row=0, column=3, sticky=tk.EW, padx=(4, 0)
        )
        proj_frame.columnconfigure(1, weight=1)

        action_frame = ttk.Frame(self.panel_frame, padding=(8, 0, 8, 6))
        action_frame.pack(fill=tk.X)
        ttk.Button(
            action_frame,
            text="KiCad Status",
            command=lambda: self._run_quick_tool("get_kicad_status", {}),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            action_frame,
            text="Run ERC",
            command=lambda: self._run_project_check("run_erc"),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            action_frame,
            text="Run DRC",
            command=lambda: self._run_project_check("run_drc"),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            action_frame,
            text="Auto-Fix",
            command=lambda: self._run_project_check("auto_fix_schematic"),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            action_frame,
            text="Quit",
            command=self.quit_app,
        ).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(
            action_frame,
            text="Hide Bubble",
            command=self.hide_to_bubble,
        ).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(
            action_frame,
            text="Clear",
            command=self._clear_chat,
        ).pack(side=tk.RIGHT)

        self.transcript = scrolledtext.ScrolledText(
            self.panel_frame,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=("Consolas", 9),
        )
        self.transcript.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        input_frame = ttk.Frame(self.panel_frame, padding=(8, 0, 8, 6))
        input_frame.pack(fill=tk.X)
        self.input_entry = ttk.Entry(input_frame)
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.input_entry.bind("<Return>", lambda _event: self._on_send())
        self.send_button = ttk.Button(input_frame, text="Send", command=self._on_send)
        self.send_button.pack(side=tk.RIGHT)

        status_bar = ttk.Label(
            self.panel_frame,
            textvariable=self.status_var,
            relief=tk.SUNKEN,
            anchor=tk.W,
            padding=(6, 2),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self._append_transcript(
            "System",
            "Offline KiCad MCP assistant ready. File edits require confirmation when "
            "'Confirm edits' is checked. Save/reload in KiCad after disk changes.",
        )

    def _build_bubble(self) -> None:
        label = tk.Label(
            self.bubble_frame,
            text="KiCad\nAI",
            bg="#0f4c81",
            fg="#ffffff",
            font=("Segoe UI", 11, "bold"),
            justify=tk.CENTER,
            cursor="hand2",
        )
        label.pack(fill=tk.BOTH, expand=True)
        for widget in (self.bubble_frame, label):
            widget.bind("<ButtonPress-1>", self._on_bubble_press)
            widget.bind("<B1-Motion>", self._on_bubble_drag)
            widget.bind("<ButtonRelease-1>", self._on_bubble_release)
            widget.bind("<Button-3>", lambda _e: self.quit_app())

    def _on_bubble_press(self, event: Any) -> None:
        self._drag_origin = (event.x_root, event.y_root)
        self._drag_moved = False
        self._bubble_start = (self.root.winfo_x(), self.root.winfo_y())

    def _on_bubble_drag(self, event: Any) -> None:
        dx = event.x_root - self._drag_origin[0]
        dy = event.y_root - self._drag_origin[1]
        if abs(dx) >= 5 or abs(dy) >= 5:
            self._drag_moved = True
        new_x = self._bubble_start[0] + dx
        new_y = self._bubble_start[1] + dy
        self._bubble_pos = (new_x, new_y)
        self.root.geometry(f"{self._bubble_size}x{self._bubble_size}+{new_x}+{new_y}")

    def _on_bubble_release(self, _event: Any) -> None:
        if not self._drag_moved:
            self.show_panel()

    def hide_to_bubble(self) -> None:
        """Collapse the chat panel into the mobile-style floating bubble icon."""
        self._mode = "bubble"
        self.root.withdraw()
        self.panel_frame.pack_forget()
        self.bubble_frame.pack(fill=tk.BOTH, expand=True)
        self.root.minsize(self._bubble_size, self._bubble_size)
        self.root.overrideredirect(True)
        if self._bubble_pos is not None:
            bx, by = self._bubble_pos
            geom = f"{self._bubble_size}x{self._bubble_size}+{bx}+{by}"
        else:
            geom = compute_dock_geometry(
                self.root.winfo_screenwidth(),
                self.root.winfo_screenheight(),
                self._bubble_size,
                self._bubble_size,
                margin_x=36,
                margin_y=110,
            )
        self.root.geometry(geom)
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()

    def show_panel(self) -> None:
        """Expand the floating chat panel from the bubble icon."""
        self._mode = "panel"
        self.root.withdraw()
        self.bubble_frame.pack_forget()
        self.panel_frame.pack(fill=tk.BOTH, expand=True)
        self.root.overrideredirect(False)
        self.root.minsize(420, 480)
        self.root.geometry(
            compute_dock_geometry(
                self.root.winfo_screenwidth(),
                self.root.winfo_screenheight(),
                self._panel_w,
                self._panel_h,
                margin_x=24,
                margin_y=80,
            )
        )
        self.root.deiconify()
        self._apply_topmost()
        self.root.lift()
        self.root.focus_force()
        self.input_entry.focus_set()

    def _poll_kicad_process(self) -> None:
        def _check() -> None:
            running = is_kicad_running()

            def _apply() -> None:
                if running:
                    self._saw_kicad = True
                    if not self._kicad_visible:
                        self._kicad_visible = True
                        self.hide_to_bubble()
                elif not running and self._kicad_visible:
                    self._kicad_visible = False
                    self._mode = "hidden"
                    if self._exit_on_kicad_close and self._saw_kicad:
                        self.quit_app()
                        return
                    self.root.withdraw()
                self.root.after(2000, self._poll_kicad_process)

            self.root.after(0, _apply)

        threading.Thread(target=_check, daemon=True).start()

    def quit_app(self) -> None:
        """Close both the floating bubble and chat panel."""
        try:
            if _PID_FILE.is_file() and _PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                _PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        self.root.destroy()

    def _apply_topmost(self) -> None:
        self.root.attributes("-topmost", bool(self.always_on_top_var.get()))

    def _activity_log_path(self) -> Path | None:
        project = self.project_var.get().strip()
        workspace = self.workspace_var.get().strip()
        if not project or not workspace:
            return None
        return Path(workspace) / project / ".kicad_mcp_activity.jsonl"

    def _poll_activity_log(self) -> None:
        try:
            log_path = self._activity_log_path()
            if log_path != self._last_activity_file:
                self._last_activity_file = log_path
                self._activity_offset = 0
            if log_path is not None:
                events, new_offset = read_activity_events(
                    log_path, self._activity_offset
                )
                self._activity_offset = new_offset
                for event in events:
                    step = str(event.get("step") or "update")
                    detail = str(event.get("detail") or "")
                    self._append_transcript(f"LIVE:{step}", detail)
                    self.status_var.set(f"Live: {step} - {detail[:60]}")
        finally:
            self.root.after(250, self._poll_activity_log)

    def _on_model_changed(self, _event: Any = None) -> None:
        selected = self.model_var.get().strip()
        if selected:
            self.session.model = selected
            self.status_var.set(f"Active model: {selected}")

    def _append_transcript(self, speaker: str, text: str) -> None:
        def _insert() -> None:
            self.transcript.configure(state=tk.NORMAL)
            self.transcript.insert(tk.END, f"[{speaker}]\n{text.strip()}\n\n")
            self.transcript.see(tk.END)
            self.transcript.configure(state=tk.DISABLED)

        if threading.current_thread() is threading.main_thread():
            _insert()
        else:
            self.root.after(0, _insert)

    def _set_busy(self, busy: bool, status: str) -> None:
        def _update() -> None:
            self._busy = busy
            self.send_button.configure(state=tk.DISABLED if busy else tk.NORMAL)
            self.status_var.set(status)

        if threading.current_thread() is threading.main_thread():
            _update()
        else:
            self.root.after(0, _update)

    def _confirm_mutating_tool(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> bool:
        if not self.confirm_edits_var.get():
            return True

        decision = {"approved": False}
        done = threading.Event()
        preview = format_tool_preview(tool_name, arguments)

        def _ask() -> None:
            try:
                decision["approved"] = bool(
                    messagebox.askyesno(
                        "Confirm KiCad Tool Execution",
                        f"{preview}\n\nProceed?",
                        parent=self.root,
                    )
                )
            finally:
                done.set()

        self.root.after(0, _ask)
        done.wait()
        return decision["approved"]

    def _refresh_models(self, async_run: bool = False) -> None:
        def _fetch() -> None:
            try:
                models = list_ollama_models(host=self.host)
                names = [str(item["name"]) for item in models if item.get("name")]
            except Exception as exc:
                self.root.after(
                    0, lambda: self.status_var.set(f"Ollama unavailable: {exc}")
                )
                return

            def _apply() -> None:
                self.model_combo["values"] = names
                if names and self.model_var.get() not in names:
                    self.model_var.set(names[0])
                    self.session.model = names[0]
                self.status_var.set(
                    f"Connected to {self.host} ({len(names)} local models)"
                )

            self.root.after(0, _apply)

        if async_run:
            threading.Thread(target=_fetch, daemon=True).start()
        else:
            _fetch()

    def _clear_chat(self) -> None:
        self.session.reset()
        self.transcript.configure(state=tk.NORMAL)
        self.transcript.delete("1.0", tk.END)
        self.transcript.configure(state=tk.DISABLED)
        self._append_transcript("System", "Conversation cleared.")

    def _run_project_check(self, tool_name: str) -> None:
        project = self.project_var.get().strip()
        if not project:
            messagebox.showinfo(
                "Project Required",
                "Enter an active project name before running ERC or DRC.",
                parent=self.root,
            )
            return
        self._run_quick_tool(tool_name, {"project_name": project})

    def _run_quick_tool(self, tool_name: str, arguments: dict[str, Any]) -> None:
        if self._busy:
            return
        self._set_busy(True, f"Running {tool_name}...")

        def _worker() -> None:
            try:
                outcome = dispatch_tool_call(tool_name, arguments)
                self._append_transcript(
                    f"Tool:{tool_name}",
                    json.dumps(outcome, indent=2, default=str),
                )
            finally:
                self._set_busy(False, "Ready")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_send(self) -> None:
        if self._busy:
            return
        prompt = self.input_entry.get().strip()
        if not prompt:
            return
        self._on_model_changed()
        self.input_entry.delete(0, tk.END)
        project = self.project_var.get().strip()
        effective_prompt = (
            f"[Active KiCad project: {project}]\n{prompt}" if project else prompt
        )
        self._append_transcript("You", prompt)
        self._set_busy(True, f"Thinking with {self.session.model}...")

        def _worker() -> None:
            try:
                result = self.session.send(
                    effective_prompt,
                    on_tool_event=lambda event: self._append_transcript(
                        f"Tool:{event['name']}",
                        json.dumps(event["outcome"], indent=2, default=str),
                    ),
                )
                self._append_transcript(
                    f"Assistant ({result['model']})",
                    result["reply"] or "(empty response)",
                )
                self._set_busy(False, f"Ready ({self.session.model})")
            except Exception as exc:
                self._append_transcript("Error", str(exc))
                self._set_busy(False, "Error communicating with Ollama")

        threading.Thread(target=_worker, daemon=True).start()

    def run(self) -> None:
        """Start the Tkinter event loop."""
        self.root.mainloop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Launch the floating offline KiCad MCP assistant window."
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--host", default=DEFAULT_OLLAMA_HOST)
    parser.add_argument("--workspace", help="Override KICAD_MCP_WORKSPACE.")
    parser.add_argument("--project", default="", help="Initial active project name.")
    parser.add_argument(
        "--expanded",
        action="store_true",
        help="Start with the full chat panel open instead of the floating bubble icon.",
    )
    parser.add_argument(
        "--watch-kicad",
        action="store_true",
        help="Auto-show the floating bubble whenever KiCad is open and hide it when KiCad closes.",
    )
    parser.add_argument(
        "--exit-on-kicad-close",
        action="store_true",
        help="Exit the assistant process automatically when KiCad closes.",
    )
    args = parser.parse_args(argv)

    if not _acquire_single_instance():
        return

    window = KiCadAssistantWindow(
        model=args.model,
        host=args.host,
        workspace=args.workspace,
        project_name=args.project,
        start_minimized=not args.expanded,
        watch_kicad=args.watch_kicad,
        exit_on_kicad_close=args.exit_on_kicad_close,
    )
    window.run()


if __name__ == "__main__":
    main()
