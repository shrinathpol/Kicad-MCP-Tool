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
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any

from .agent_router import VALID_PHASE_MODES
from .core import workspace_root
from .ipc_bridge import format_live_selection_context, get_ipc_client
from .ollama_chat import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_HOST,
    MUTATING_TOOLS,
    OllamaChatSession,
    dispatch_tool_call,
    is_loopback_url,
    list_ollama_models,
    test_provider_connection,
)
from .settings import (
    get_active_provider_config,
    load_settings,
    save_settings,
)
from .settings_dialog import SettingsDialog
from .setup_check import discover_projects
from .setup_dialog import SetupWizardDialog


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
        self.settings = load_settings()
        runtime_cfg = self.settings["runtime"]
        provider_cfg = get_active_provider_config(self.settings)

        effective_workspace = workspace or runtime_cfg.get("default_workspace") or ""
        if effective_workspace:
            os.environ["KICAD_MCP_WORKSPACE"] = str(
                Path(effective_workspace).expanduser().resolve()
            )

        use_saved_provider = (model == DEFAULT_MODEL and host == DEFAULT_OLLAMA_HOST)
        active_provider = provider_cfg["id"] if use_saved_provider else "ollama"
        active_api_type = provider_cfg["api_type"] if use_saved_provider else "ollama"
        active_host = provider_cfg["base_url"] if use_saved_provider else host
        active_model = (provider_cfg.get("model") or model) if use_saved_provider else model
        active_api_key = provider_cfg.get("api_key", "") if use_saved_provider else ""
        allow_remote = bool(self.settings.get("allow_online_apis", False))
        if not allow_remote and not is_loopback_url(active_host):
            active_provider = "ollama"
            active_api_type = "ollama"
            active_host = DEFAULT_OLLAMA_HOST
            active_model = DEFAULT_MODEL
            active_api_key = ""

        self.host = active_host
        self._watch_kicad = watch_kicad
        self._exit_on_kicad_close = exit_on_kicad_close
        self._saw_kicad = False
        self._kicad_visible = not watch_kicad
        self.root = tk.Tk()
        self.root.title("KiCad AI Assistant")
        self._apply_window_icon()
        self._panel_w = 580
        self._panel_h = 680
        self._bubble_size = 72
        self._mode = "hidden"
        self._bubble_pos: tuple[int, int] | None = None

        self.always_on_top_var = tk.BooleanVar(value=bool(runtime_cfg.get("always_on_top", True)))
        self.confirm_edits_var = tk.BooleanVar(value=bool(runtime_cfg.get("confirm_edits", True)))
        self.model_var = tk.StringVar(value=active_model)
        self.phase_var = tk.StringVar(value=str(runtime_cfg.get("phase_mode", "auto")))
        self.project_var = tk.StringVar(value=project_name)
        self.workspace_var = tk.StringVar(value=str(workspace_root()))
        self.status_var = tk.StringVar(value="Ready (offline localhost)")

        self._busy = False
        self._activity_offset = 0
        self._last_activity_file: Path | None = None
        self._drag_origin = (0, 0)
        self._drag_moved = False
        self.session = OllamaChatSession(
            model=active_model,
            host=active_host,
            allow_remote=allow_remote,
            confirm_mutating_tool=self._confirm_mutating_tool,
            num_ctx=int(runtime_cfg.get("num_ctx", 4096)),
            phase_mode=str(runtime_cfg.get("phase_mode", "auto")),
            think=False if runtime_cfg.get("disable_thinking", True) else None,
            api_type=active_api_type,
            api_key=active_api_key,
            provider_name=active_provider,
        )

        self.root.configure(bg="#0f172a")
        self.panel_frame = tk.Frame(self.root, bg="#0f172a")
        self.bubble_frame = tk.Frame(
            self.root,
            bg="#0f4c81",
            highlightbackground="#38bdf8",
            highlightcolor="#38bdf8",
            highlightthickness=3,
            cursor="hand2",
        )
        self._placeholder = "Ask KiCad AI anything... (e.g. 'Design a 5V USB-C ESP32 board' or 'Fix ERC')"
        self._has_placeholder = False
        self._apply_dark_theme()
        self._build_ui()
        self._build_bubble()
        self._refresh_projects()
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

    def _apply_window_icon(self) -> None:
        meipass = getattr(sys, "_MEIPASS", None)
        candidates = []
        if meipass:
            candidates.append(Path(meipass) / "installer" / "kicad_ai_icon.ico")
        candidates.append(Path(__file__).resolve().parents[2] / "installer" / "kicad_ai_icon.ico")
        for ico in candidates:
            if ico.is_file():
                try:
                    self.root.iconbitmap(default=str(ico))
                    return
                except tk.TclError:
                    pass

    def _apply_dark_theme(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TCombobox", fieldbackground="#0f172a", background="#334155", foreground="#f8fafc")
        style.map("TCombobox", fieldbackground=[("readonly", "#0f172a")], foreground=[("readonly", "#f8fafc")])

    def _btn(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        *,
        bg: str = "#334155",
        fg: str = "#f8fafc",
        active_bg: str = "#475569",
        bold: bool = False,
        padx: int = 8,
        pady: int = 3,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active_bg,
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            padx=padx,
            pady=pady,
            font=("Segoe UI", 8, "bold" if bold else "normal"),
            cursor="hand2",
        )

    def _build_ui(self) -> None:
        # 1. Branded Header Bar
        header = tk.Frame(self.panel_frame, bg="#1e293b", padx=10, pady=8)
        header.pack(fill=tk.X)

        tk.Label(
            header,
            text="KiCad AI",
            bg="#1e293b",
            fg="#38bdf8",
            font=("Segoe UI", 11, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.mode_badge = tk.Label(
            header,
            text="OFFLINE",
            bg="#15803d",
            fg="#ffffff",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=2,
        )
        self.mode_badge.pack(side=tk.LEFT)
        self._update_mode_badge()

        self._btn(header, "Quit", self.quit_app, bg="#475569", active_bg="#dc2626").pack(
            side=tk.RIGHT, padx=(4, 0)
        )
        self._btn(header, "Hide", self.hide_to_bubble, bg="#334155").pack(
            side=tk.RIGHT, padx=(4, 0)
        )
        self._btn(header, "Settings", self._open_settings, bg="#0284c7", active_bg="#0369a1", bold=True).pack(
            side=tk.RIGHT, padx=(4, 0)
        )
        self._btn(header, "Setup", self._open_setup_wizard, bg="#334155").pack(
            side=tk.RIGHT, padx=(4, 0)
        )

        # 2. Project / Model / Phase Selector Card
        ctx_frame = tk.Frame(self.panel_frame, bg="#162032", padx=10, pady=7)
        ctx_frame.pack(fill=tk.X)

        tk.Label(ctx_frame, text="Project:", bg="#162032", fg="#94a3b8", font=("Segoe UI", 8, "bold")).grid(
            row=0, column=0, sticky=tk.W
        )
        self.project_combo = ttk.Combobox(
            ctx_frame,
            textvariable=self.project_var,
            width=18,
            state="normal",
        )
        self.project_combo.grid(row=0, column=1, sticky=tk.EW, padx=(4, 6))
        self._btn(ctx_frame, "Folder", self._browse_workspace, bg="#334155", padx=6, pady=2).grid(
            row=0, column=2, padx=(0, 8)
        )

        tk.Label(ctx_frame, text="Phase:", bg="#162032", fg="#94a3b8", font=("Segoe UI", 8, "bold")).grid(
            row=0, column=3, sticky=tk.W
        )
        self.phase_combo = ttk.Combobox(
            ctx_frame,
            textvariable=self.phase_var,
            values=list(VALID_PHASE_MODES),
            width=10,
            state="readonly",
        )
        self.phase_combo.grid(row=0, column=4, sticky=tk.W, padx=(4, 0))
        self.phase_combo.bind("<<ComboboxSelected>>", self._on_phase_changed)

        tk.Label(ctx_frame, text="Model:", bg="#162032", fg="#94a3b8", font=("Segoe UI", 8, "bold")).grid(
            row=1, column=0, sticky=tk.W, pady=(6, 0)
        )
        self.model_combo = ttk.Combobox(
            ctx_frame,
            textvariable=self.model_var,
            width=22,
            state="normal",
        )
        self.model_combo.grid(row=1, column=1, sticky=tk.EW, padx=(4, 6), pady=(6, 0))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_changed)
        self._btn(ctx_frame, "Refresh", lambda: self._refresh_models(True), bg="#334155", padx=6, pady=2).grid(
            row=1, column=2, padx=(0, 8), pady=(6, 0)
        )

        toggles = tk.Frame(ctx_frame, bg="#162032")
        toggles.grid(row=1, column=3, columnspan=2, sticky=tk.E, pady=(6, 0))
        tk.Checkbutton(
            toggles,
            text="On Top",
            variable=self.always_on_top_var,
            command=self._apply_topmost,
            bg="#162032",
            fg="#cbd5e1",
            selectcolor="#0f172a",
            activebackground="#162032",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=(0, 6))
        tk.Checkbutton(
            toggles,
            text="Confirm Edits",
            variable=self.confirm_edits_var,
            bg="#162032",
            fg="#cbd5e1",
            selectcolor="#0f172a",
            activebackground="#162032",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)
        ctx_frame.columnconfigure(1, weight=1)

        # 3. One-Click Tools Bar
        action_frame = tk.Frame(self.panel_frame, bg="#0f172a", padx=10, pady=6)
        action_frame.pack(fill=tk.X)
        self._btn(action_frame, "ERC", lambda: self._run_project_check("run_erc"), bg="#1e3a5f", active_bg="#0284c7").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._btn(action_frame, "DRC", lambda: self._run_project_check("run_drc"), bg="#1e3a5f", active_bg="#0284c7").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._btn(action_frame, "Auto-Fix", lambda: self._run_project_check("auto_fix_schematic"), bg="#1e3a5f", active_bg="#0284c7").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._btn(action_frame, "Live Selection", lambda: self._run_quick_tool("get_live_selection", {}), bg="#1e3a5f", active_bg="#0284c7").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._btn(action_frame, "Visual", lambda: self._run_project_check("inspect_visual_layout"), bg="#1e3a5f", active_bg="#0284c7").pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self._btn(action_frame, "Clear", self._clear_chat, bg="#334155").pack(side=tk.RIGHT)

        # 4. Beginner Quick-Prompt Chips
        chips_frame = tk.Frame(self.panel_frame, bg="#0f172a", padx=10, pady=2)
        chips_frame.pack(fill=tk.X, pady=(0, 4))
        for label, prompt_text in (
            ("New PCB", "Help me plan a new PCB project using the 6-point pre-design checklist."),
            ("Fix ERC/DRC", "Run ERC and schematic rule checks on the active project and fix any issues."),
            ("JLCPCB 4L Rules", "Apply the jlcpcb_4L_jlc04161h fab profile to the active project."),
            ("50Ω RF Trace", "Calculate the 50 Ohm microstrip trace width for JLCPCB 4-layer JLC04161H."),
        ):
            self._btn(
                chips_frame,
                label,
                lambda p=prompt_text: self._send_quick_prompt(p),
                bg="#1e293b",
                fg="#7dd3fc",
                active_bg="#0369a1",
                padx=7,
                pady=2,
            ).pack(side=tk.LEFT, padx=(0, 5))

        # 5. Color-Coded Chat Transcript
        self.transcript = scrolledtext.ScrolledText(
            self.panel_frame,
            wrap=tk.WORD,
            state=tk.DISABLED,
            bg="#0b1220",
            fg="#e2e8f0",
            insertbackground="#38bdf8",
            relief=tk.FLAT,
            padx=10,
            pady=8,
            font=("Segoe UI", 9),
        )
        self.transcript.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))
        self.transcript.tag_configure("speaker_user", foreground="#38bdf8", font=("Segoe UI", 9, "bold"))
        self.transcript.tag_configure("speaker_ai", foreground="#4ade80", font=("Segoe UI", 9, "bold"))
        self.transcript.tag_configure("speaker_tool", foreground="#94a3b8", font=("Consolas", 8, "bold"))
        self.transcript.tag_configure("speaker_err", foreground="#f87171", font=("Segoe UI", 9, "bold"))
        self.transcript.tag_configure("body_tool", foreground="#94a3b8", font=("Consolas", 8))
        self.transcript.tag_configure("body_normal", foreground="#e2e8f0", font=("Segoe UI", 9))

        # 6. Chat Input Bar
        input_frame = tk.Frame(self.panel_frame, bg="#1e293b", padx=10, pady=8)
        input_frame.pack(fill=tk.X)
        self.input_entry = tk.Entry(
            input_frame,
            bg="#0f172a",
            fg="#f8fafc",
            insertbackground="#38bdf8",
            relief=tk.FLAT,
            font=("Segoe UI", 10),
        )
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        self.input_entry.bind("<Return>", lambda _event: self._on_send())
        self.input_entry.bind("<FocusIn>", self._clear_placeholder)
        self.input_entry.bind("<FocusOut>", self._restore_placeholder)
        self._restore_placeholder()

        self.send_button = self._btn(
            input_frame,
            "Send",
            self._on_send,
            bg="#0284c7",
            active_bg="#0369a1",
            bold=True,
            padx=14,
            pady=6,
        )
        self.send_button.pack(side=tk.RIGHT)

        status_bar = tk.Label(
            self.panel_frame,
            textvariable=self.status_var,
            bg="#020617",
            fg="#94a3b8",
            anchor=tk.W,
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self._append_transcript(
            "System",
            "KiCad AI is ready (offline localhost by default). Pick a project above, click a quick chip, "
            "or ask anything below. Click 'Setup' for a 1-click health check or 'Settings' to add APIs.",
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

    def _on_phase_changed(self, _event: Any = None) -> None:
        selected = self.phase_var.get().strip()
        if selected:
            self.session.set_phase_mode(selected)
            self.status_var.set(
                f"Phase mode: {self.session.phase_mode} "
                f"({len(self.session.tools)}/{len(self.session.all_tools)} tools)"
            )

    def _append_transcript(self, speaker: str, text: str) -> None:
        def _insert() -> None:
            self.transcript.configure(state=tk.NORMAL)
            low = speaker.lower()
            if low == "you":
                s_tag, b_tag = "speaker_user", "body_normal"
            elif low.startswith("assistant"):
                s_tag, b_tag = "speaker_ai", "body_normal"
            elif low == "error":
                s_tag, b_tag = "speaker_err", "body_normal"
            elif low.startswith(("tool:", "live:")):
                s_tag, b_tag = "speaker_tool", "body_tool"
            else:
                s_tag, b_tag = "speaker_tool", "body_normal"
            self.transcript.insert(tk.END, f"{speaker}\n", s_tag)
            self.transcript.insert(tk.END, f"{text.strip()}\n\n", b_tag)
            self.transcript.see(tk.END)
            self.transcript.configure(state=tk.DISABLED)

        if threading.current_thread() is threading.main_thread():
            _insert()
        else:
            self.root.after(0, _insert)

    def _clear_placeholder(self, _event: Any = None) -> None:
        if self._has_placeholder:
            self.input_entry.delete(0, tk.END)
            self.input_entry.configure(fg="#f8fafc")
            self._has_placeholder = False

    def _restore_placeholder(self, _event: Any = None) -> None:
        if not self.input_entry.get().strip():
            self.input_entry.delete(0, tk.END)
            self.input_entry.insert(0, self._placeholder)
            self.input_entry.configure(fg="#64748b")
            self._has_placeholder = True

    def _refresh_projects(self) -> None:
        ws = Path(self.workspace_var.get().strip() or str(workspace_root()))
        projects = discover_projects(ws)
        if hasattr(self, "project_combo"):
            self.project_combo["values"] = projects
            if projects and not self.project_var.get().strip():
                self.project_var.set(projects[0])

    def _browse_workspace(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="Select KiCad Projects Workspace Folder",
            initialdir=self.workspace_var.get().strip() or str(workspace_root()),
        )
        if chosen:
            resolved = str(Path(chosen).expanduser().resolve())
            os.environ["KICAD_MCP_WORKSPACE"] = resolved
            self.workspace_var.set(resolved)
            self._refresh_projects()
            self.status_var.set(f"Workspace switched to {resolved}")

    def _open_setup_wizard(self) -> None:
        SetupWizardDialog(
            parent=self.root,
            ollama_host=self.host,
            on_open_settings=self._open_settings,
        )

    def _send_quick_prompt(self, prompt_text: str) -> None:
        if self._busy:
            return
        self._clear_placeholder()
        self.input_entry.delete(0, tk.END)
        self.input_entry.insert(0, prompt_text)
        self._on_send()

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

    def _update_mode_badge(self) -> None:
        if not hasattr(self, "mode_badge"):
            return
        if is_loopback_url(self.session.host):
            self.mode_badge.configure(text=f"OFFLINE ({self.session.provider_name})", bg="#15803d")
        else:
            self.mode_badge.configure(text=f"ONLINE ({self.session.provider_name})", bg="#b45309")

    def _open_settings(self) -> None:
        SettingsDialog(
            parent=self.root,
            current_settings=self.settings,
            on_save=self._apply_settings,
        )

    def _apply_settings(self, new_settings: dict[str, Any]) -> None:
        saved_path = save_settings(new_settings)
        self.settings = load_settings(saved_path)
        runtime_cfg = self.settings["runtime"]
        provider_cfg = get_active_provider_config(self.settings)
        allow_remote = bool(self.settings.get("allow_online_apis", False))

        default_ws = str(runtime_cfg.get("default_workspace") or "").strip()
        if default_ws:
            resolved_ws = str(Path(default_ws).expanduser().resolve())
            os.environ["KICAD_MCP_WORKSPACE"] = resolved_ws
            self.workspace_var.set(resolved_ws)

        self.always_on_top_var.set(bool(runtime_cfg.get("always_on_top", True)))
        self.confirm_edits_var.set(bool(runtime_cfg.get("confirm_edits", True)))
        self._apply_topmost()

        phase_mode = str(runtime_cfg.get("phase_mode", "auto"))
        self.phase_var.set(phase_mode)
        self.host = str(provider_cfg["base_url"])
        model_name = str(provider_cfg.get("model") or DEFAULT_MODEL)
        self.model_var.set(model_name)

        self.session.configure_provider(
            provider_name=str(provider_cfg["id"]),
            api_type=str(provider_cfg["api_type"]),
            base_url=self.host,
            model=model_name,
            api_key=str(provider_cfg.get("api_key") or ""),
            allow_remote=allow_remote,
            num_ctx=int(runtime_cfg.get("num_ctx", 4096)),
            think=False if runtime_cfg.get("disable_thinking", True) else None,
            phase_mode=phase_mode,
        )
        self._update_mode_badge()
        self._append_transcript(
            "System",
            f"Settings saved ({saved_path}). Active provider: {self.session.provider_name} "
            f"[{self.session.api_type}] model={self.session.model}.",
        )
        self._refresh_models(async_run=True)

    def _refresh_models(self, async_run: bool = False) -> None:
        def _fetch() -> None:
            try:
                res = test_provider_connection(
                    api_type=self.session.api_type,
                    base_url=self.session.host,
                    api_key=self.session.api_key,
                    allow_remote=self.session.allow_remote,
                )
                names = [str(name) for name in (res.get("models") or []) if name]
                detail = str(res.get("detail") or f"Connected to {self.session.host}")
            except Exception as exc:
                self.root.after(
                    0, lambda: self.status_var.set(f"{self.session.provider_name} unavailable: {exc}")
                )
                return

            def _apply() -> None:
                self.model_combo["values"] = names
                if names and not self.model_var.get().strip():
                    self.model_var.set(names[0])
                    self.session.model = names[0]
                self.status_var.set(detail)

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
        if self._has_placeholder:
            return
        prompt = self.input_entry.get().strip()
        if not prompt:
            return
        self._on_model_changed()
        self.input_entry.delete(0, tk.END)
        project = self.project_var.get().strip()
        self._append_transcript("You", prompt)
        self._set_busy(True, f"Thinking with {self.session.model}...")

        def _worker() -> None:
            try:
                prefix_lines: list[str] = []
                if project:
                    prefix_lines.append(f"[Active KiCad project: {project}]")
                try:
                    live_sel = get_ipc_client().get_live_selection(timeout_ms=400)
                    sel_ctx = format_live_selection_context(live_sel)
                    if sel_ctx:
                        prefix_lines.append(sel_ctx)
                except Exception:
                    pass
                effective_prompt = (
                    "\n".join(prefix_lines) + "\n" + prompt if prefix_lines else prompt
                )
                result = self.session.send(
                    effective_prompt,
                    on_tool_event=lambda event: self._append_transcript(
                        f"Tool:{event['name']}",
                        json.dumps(event["outcome"], indent=2, default=str),
                    ),
                )
                self._append_transcript(
                    f"Assistant ({result['model']} | {result['phase']} {result['active_tool_count']}/{result['total_tool_count']} tools)",
                    result["reply"] or "(empty response)",
                )
                self._set_busy(
                    False,
                    f"Ready ({self.session.model} | phase={result['phase']} {result['active_tool_count']}/{result['total_tool_count']} tools)",
                )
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
