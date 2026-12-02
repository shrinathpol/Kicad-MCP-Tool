from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from .setup_check import install_kicad_plugin_and_shortcuts, run_setup_diagnostics


class SetupWizardDialog:
    """In-app health check and 1-click setup assistant for KiCad AI."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        ollama_host: str = "http://127.0.0.1:11434",
        on_open_settings: Callable[[], None] | None = None,
    ) -> None:
        self.parent = parent
        self.ollama_host = ollama_host
        self.on_open_settings = on_open_settings

        self.win = tk.Toplevel(parent)
        self.win.title("KiCad AI — Setup & Health Check")
        self.win.geometry("600x460")
        self.win.minsize(540, 400)
        self.win.configure(bg="#0f172a")
        self.win.transient(parent)
        self.win.grab_set()

        self.status_var = tk.StringVar(value="Checking local KiCad 10, ngspice, IPC, and Ollama...")
        self._rows_frame: tk.Frame | None = None
        self._build_ui()
        self._run_checks_async()

    def _build_ui(self) -> None:
        header = tk.Frame(self.win, bg="#1e293b", padx=14, pady=12)
        header.pack(fill=tk.X)
        tk.Label(
            header,
            text="KiCad AI Setup & Health Check",
            bg="#1e293b",
            fg="#f8fafc",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor=tk.W)
        tk.Label(
            header,
            text="Verify your local offline environment or install the KiCad plugin & Desktop launcher in 1 click.",
            bg="#1e293b",
            fg="#94a3b8",
            font=("Segoe UI", 9),
        ).pack(anchor=tk.W, pady=(2, 0))

        self._rows_frame = tk.Frame(self.win, bg="#0f172a", padx=14, pady=10)
        self._rows_frame.pack(fill=tk.BOTH, expand=True)

        actions = tk.Frame(self.win, bg="#1e293b", padx=12, pady=10)
        actions.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Button(
            actions,
            text="Install KiCad Plugin & Desktop Shortcut",
            command=self._install_shortcuts,
            bg="#0284c7",
            fg="#ffffff",
            activebackground="#0369a1",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_open_settings is not None:
            tk.Button(
                actions,
                text="Open API Settings",
                command=self._open_settings,
                bg="#334155",
                fg="#f8fafc",
                activebackground="#475569",
                activeforeground="#ffffff",
                relief=tk.FLAT,
                padx=10,
                pady=5,
                font=("Segoe UI", 9),
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            actions,
            text="Re-Check",
            command=self._run_checks_async,
            bg="#334155",
            fg="#f8fafc",
            activebackground="#475569",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=5,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(side=tk.LEFT)

        tk.Button(
            actions,
            text="Close",
            command=self.win.destroy,
            bg="#475569",
            fg="#ffffff",
            activebackground="#64748b",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        tk.Label(
            self.win,
            textvariable=self.status_var,
            bg="#0b1220",
            fg="#94a3b8",
            anchor=tk.W,
            padx=12,
            pady=4,
            font=("Segoe UI", 8),
        ).pack(fill=tk.X, side=tk.BOTTOM)

    def _open_settings(self) -> None:
        self.win.destroy()
        if self.on_open_settings is not None:
            self.on_open_settings()

    def _install_shortcuts(self) -> None:
        self.status_var.set("Installing KiCad 10 plugin loader and Desktop/Start Menu shortcuts...")

        def _worker() -> None:
            try:
                res = install_kicad_plugin_and_shortcuts()
                msg = (
                    f"Plugin installed:\n{res['plugin_loader']}\n\n"
                    f"Shortcuts created ({len(res['shortcuts'])}):\n"
                    + "\n".join(res["shortcuts"])
                )
                self.win.after(0, lambda: messagebox.showinfo("Setup Complete", msg, parent=self.win))
                self.win.after(0, self._run_checks_async)
            except Exception as exc:
                self.win.after(
                    0, lambda: messagebox.showerror("Install Error", str(exc), parent=self.win)
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _render_checks(self, report: dict[str, Any]) -> None:
        if self._rows_frame is None:
            return
        for child in self._rows_frame.winfo_children():
            child.destroy()

        for item in report.get("checks") or []:
            row = tk.Frame(self._rows_frame, bg="#1e293b", padx=10, pady=6)
            row.pack(fill=tk.X, pady=3)

            if item["ok"]:
                badge_text, badge_bg = "READY", "#15803d"
            elif item.get("optional"):
                badge_text, badge_bg = "OPTIONAL", "#475569"
            else:
                badge_text, badge_bg = "ACTION", "#b45309"

            tk.Label(
                row,
                text=badge_text,
                bg=badge_bg,
                fg="#ffffff",
                font=("Segoe UI", 8, "bold"),
                width=9,
                pady=2,
            ).pack(side=tk.LEFT, padx=(0, 10))

            text_col = tk.Frame(row, bg="#1e293b")
            text_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(
                text_col,
                text=str(item["label"]),
                bg="#1e293b",
                fg="#f8fafc",
                font=("Segoe UI", 9, "bold"),
                anchor=tk.W,
            ).pack(fill=tk.X)
            tk.Label(
                text_col,
                text=str(item["detail"]),
                bg="#1e293b",
                fg="#cbd5e1",
                font=("Segoe UI", 8),
                anchor=tk.W,
                wraplength=440,
                justify=tk.LEFT,
            ).pack(fill=tk.X)

        ready_msg = (
            "All core components are ready!"
            if report.get("ready")
            else "One or more core components need attention (see ACTION items above)."
        )
        self.status_var.set(
            f"{ready_msg}  |  Projects found: {len(report.get('projects_found') or [])}"
        )

    def _run_checks_async(self) -> None:
        self.status_var.set("Running local diagnostics...")

        def _worker() -> None:
            report = run_setup_diagnostics(ollama_host=self.ollama_host)
            self.win.after(0, lambda: self._render_checks(report))

        threading.Thread(target=_worker, daemon=True).start()
