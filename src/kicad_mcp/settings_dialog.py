from __future__ import annotations

import copy
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from .agent_router import VALID_PHASE_MODES
from .ollama_chat import is_loopback_url, test_provider_connection
from .settings import (
    BUILTIN_PROVIDERS,
    VALID_API_TYPES,
    default_settings_path,
    list_provider_choices,
    normalize_settings,
    remove_custom_api,
    upsert_custom_api,
)


class SettingsDialog:
    """Tabbed settings window for managing local Ollama, cloud/custom APIs, BOM keys, and VRAM."""

    def __init__(
        self,
        parent: tk.Misc,
        current_settings: dict[str, Any],
        on_save: Callable[[dict[str, Any]], None],
    ) -> None:
        self.parent = parent
        self.working = normalize_settings(copy.deepcopy(current_settings))
        self.on_save = on_save

        self.win = tk.Toplevel(parent)
        self.win.title("KiCad AI Settings — APIs, Connectors & Preferences")
        self.win.geometry("620x560")
        self.win.minsize(560, 480)
        self.win.transient(parent)
        self.win.grab_set()

        self.show_keys_var = tk.BooleanVar(value=False)
        self.allow_online_var = tk.BooleanVar(value=bool(self.working["allow_online_apis"]))
        self.status_var = tk.StringVar(
            value=f"Stored locally (outside git): {default_settings_path()}"
        )

        # Tab 1 vars (Active / Built-in provider editor)
        self.active_provider_var = tk.StringVar(value=self.working["active_provider"])
        self.edit_provider_var = tk.StringVar(value=self.working["active_provider"])
        self.prov_api_type_var = tk.StringVar()
        self.prov_base_url_var = tk.StringVar()
        self.prov_api_key_var = tk.StringVar()
        self.prov_model_var = tk.StringVar()

        # Tab 2 vars (Custom API editor)
        self.custom_id_var = tk.StringVar()
        self.custom_name_var = tk.StringVar()
        self.custom_type_var = tk.StringVar(value="openai_compatible")
        self.custom_url_var = tk.StringVar()
        self.custom_key_var = tk.StringVar()
        self.custom_model_var = tk.StringVar()

        # Tab 3 vars (Parts / BOM connectors)
        connectors = self.working["connectors"]
        self.lcsc_db_var = tk.StringVar(value=connectors.get("lcsc_offline_db_path", ""))
        self.digikey_id_var = tk.StringVar(value=connectors.get("digikey_client_id", ""))
        self.digikey_secret_var = tk.StringVar(value=connectors.get("digikey_client_secret", ""))
        self.mouser_key_var = tk.StringVar(value=connectors.get("mouser_api_key", ""))
        self.octopart_id_var = tk.StringVar(value=connectors.get("octopart_client_id", ""))
        self.octopart_secret_var = tk.StringVar(value=connectors.get("octopart_client_secret", ""))

        # Tab 4 vars (KiCad & VRAM)
        runtime = self.working["runtime"]
        self.workspace_var = tk.StringVar(value=runtime.get("default_workspace", ""))
        self.phase_mode_var = tk.StringVar(value=runtime.get("phase_mode", "auto"))
        self.num_ctx_var = tk.StringVar(value=str(runtime.get("num_ctx", 4096)))
        self.disable_thinking_var = tk.BooleanVar(value=bool(runtime.get("disable_thinking", True)))
        self.always_on_top_var = tk.BooleanVar(value=bool(runtime.get("always_on_top", True)))
        self.confirm_edits_var = tk.BooleanVar(value=bool(runtime.get("confirm_edits", True)))

        self._secret_entries: list[ttk.Entry] = []
        self._build_ui()
        self._reload_provider_dropdowns()
        self._load_provider_into_editor(self.edit_provider_var.get())
        self._refresh_custom_list()

    def _build_ui(self) -> None:
        notebook = ttk.Notebook(self.win)
        notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 6))

        tab_ai = ttk.Frame(notebook, padding=10)
        tab_custom = ttk.Frame(notebook, padding=10)
        tab_bom = ttk.Frame(notebook, padding=10)
        tab_runtime = ttk.Frame(notebook, padding=10)

        notebook.add(tab_ai, text="AI & APIs")
        notebook.add(tab_custom, text="Custom APIs")
        notebook.add(tab_bom, text="BOM / Parts APIs")
        notebook.add(tab_runtime, text="KiCad & VRAM")

        self._build_ai_tab(tab_ai)
        self._build_custom_tab(tab_custom)
        self._build_bom_tab(tab_bom)
        self._build_runtime_tab(tab_runtime)

        bottom = ttk.Frame(self.win, padding=(10, 4, 10, 8))
        bottom.pack(fill=tk.X)
        ttk.Checkbutton(
            bottom,
            text="Show API Keys",
            variable=self.show_keys_var,
            command=self._toggle_secret_visibility,
        ).pack(side=tk.LEFT)
        ttk.Button(bottom, text="Cancel", command=self.win.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(bottom, text="Save & Apply", command=self._save_and_close).pack(side=tk.RIGHT)

        status_bar = ttk.Label(
            self.win,
            textvariable=self.status_var,
            relief=tk.SUNKEN,
            anchor=tk.W,
            padding=(8, 3),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    def _add_secret_entry(self, parent: tk.Misc, variable: tk.StringVar, **grid_kwargs: Any) -> ttk.Entry:
        entry = ttk.Entry(parent, textvariable=variable, show="*")
        entry.grid(**grid_kwargs)
        self._secret_entries.append(entry)
        return entry

    def _toggle_secret_visibility(self) -> None:
        mask = "" if self.show_keys_var.get() else "*"
        for entry in self._secret_entries:
            entry.configure(show=mask)

    def _build_ai_tab(self, frame: ttk.Frame) -> None:
        ttk.Checkbutton(
            frame,
            text="Allow Online / External APIs (opt-in; unchecked = strict localhost offline mode)",
            variable=self.allow_online_var,
        ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 10))

        ttk.Label(frame, text="Active Provider:").grid(row=1, column=0, sticky=tk.W, pady=4)
        self.active_combo = ttk.Combobox(
            frame,
            textvariable=self.active_provider_var,
            state="readonly",
        )
        self.active_combo.grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4)
        self.active_combo.bind("<<ComboboxSelected>>", self._on_active_provider_selected)

        ttk.Separator(frame, orient=tk.HORIZONTAL).grid(
            row=2, column=0, columnspan=3, sticky=tk.EW, pady=10
        )

        ttk.Label(frame, text="Configure Provider:").grid(row=3, column=0, sticky=tk.W, pady=4)
        self.edit_combo = ttk.Combobox(
            frame,
            textvariable=self.edit_provider_var,
            state="readonly",
        )
        self.edit_combo.grid(row=3, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4)
        self.edit_combo.bind("<<ComboboxSelected>>", self._on_edit_provider_selected)

        ttk.Label(frame, text="API Type:").grid(row=4, column=0, sticky=tk.W, pady=4)
        self.prov_type_combo = ttk.Combobox(
            frame,
            textvariable=self.prov_api_type_var,
            values=list(VALID_API_TYPES),
            state="readonly",
        )
        self.prov_type_combo.grid(row=4, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4)

        ttk.Label(frame, text="Base URL:").grid(row=5, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.prov_base_url_var).grid(
            row=5, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4
        )

        ttk.Label(frame, text="API Key:").grid(row=6, column=0, sticky=tk.W, pady=4)
        self._add_secret_entry(
            frame,
            self.prov_api_key_var,
            row=6,
            column=1,
            columnspan=2,
            sticky=tk.EW,
            padx=(6, 0),
            pady=4,
        )

        ttk.Label(frame, text="Model Name:").grid(row=7, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.prov_model_var).grid(
            row=7, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4
        )

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=8, column=0, columnspan=3, sticky=tk.EW, pady=(10, 6))
        ttk.Button(
            btn_row,
            text="Apply Provider Edits",
            command=self._commit_provider_editor,
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            btn_row,
            text="Test Connection",
            command=self._test_current_provider,
        ).pack(side=tk.LEFT)

        note = (
            "Supported built-ins: Ollama (offline localhost), OpenAI, Google Gemini "
            "(OpenAI-compatible), Anthropic Claude, OpenRouter, Groq, and LM Studio.\n"
            "Need another API? Add unlimited profiles in the 'Custom APIs' tab."
        )
        ttk.Label(frame, text=note, wraplength=560, foreground="#555555").grid(
            row=9, column=0, columnspan=3, sticky=tk.W, pady=(8, 0)
        )
        frame.columnconfigure(1, weight=1)

    def _build_custom_tab(self, frame: ttk.Frame) -> None:
        list_frame = ttk.Frame(frame)
        list_frame.grid(row=0, column=0, columnspan=3, sticky=tk.NSEW, pady=(0, 8))
        self.custom_listbox = tk.Listbox(list_frame, height=6)
        self.custom_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.custom_listbox.bind("<<ListboxSelect>>", self._on_custom_selected)
        scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.custom_listbox.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.custom_listbox.configure(yscrollcommand=scroll.set)

        ttk.Label(frame, text="Display Name:").grid(row=1, column=0, sticky=tk.W, pady=3)
        ttk.Entry(frame, textvariable=self.custom_name_var).grid(
            row=1, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=3
        )

        ttk.Label(frame, text="API Type:").grid(row=2, column=0, sticky=tk.W, pady=3)
        ttk.Combobox(
            frame,
            textvariable=self.custom_type_var,
            values=list(VALID_API_TYPES),
            state="readonly",
        ).grid(row=2, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=3)

        ttk.Label(frame, text="Base URL:").grid(row=3, column=0, sticky=tk.W, pady=3)
        ttk.Entry(frame, textvariable=self.custom_url_var).grid(
            row=3, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=3
        )

        ttk.Label(frame, text="API Key:").grid(row=4, column=0, sticky=tk.W, pady=3)
        self._add_secret_entry(
            frame,
            self.custom_key_var,
            row=4,
            column=1,
            columnspan=2,
            sticky=tk.EW,
            padx=(6, 0),
            pady=3,
        )

        ttk.Label(frame, text="Default Model:").grid(row=5, column=0, sticky=tk.W, pady=3)
        ttk.Entry(frame, textvariable=self.custom_model_var).grid(
            row=5, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=3
        )

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=6, column=0, columnspan=3, sticky=tk.EW, pady=(10, 0))
        ttk.Button(btn_row, text="Add / Update API", command=self._save_custom_api).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btn_row, text="Set Active", command=self._activate_custom_api).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btn_row, text="Delete Selected", command=self._delete_custom_api).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btn_row, text="Clear Form", command=self._clear_custom_form).pack(
            side=tk.RIGHT
        )

        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(0, weight=1)

    def _build_bom_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(
            frame,
            text=(
                "Offline-first BOM & Parts Connectors. Local SQLite snapshots work 100% offline. "
                "Live DigiKey / Mouser / Octopart keys are only used when 'Allow Online / External APIs' "
                "is enabled and you explicitly run a live stock lookup."
            ),
            wraplength=560,
            foreground="#555555",
        ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 10))

        ttk.Label(frame, text="Offline LCSC/JLCPCB DB:").grid(row=1, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.lcsc_db_var).grid(
            row=1, column=1, sticky=tk.EW, padx=(6, 6), pady=4
        )
        ttk.Button(frame, text="Browse...", command=self._browse_lcsc_db).grid(
            row=1, column=2, sticky=tk.E, pady=4
        )

        ttk.Label(frame, text="DigiKey Client ID:").grid(row=2, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.digikey_id_var).grid(
            row=2, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4
        )

        ttk.Label(frame, text="DigiKey Client Secret:").grid(row=3, column=0, sticky=tk.W, pady=4)
        self._add_secret_entry(
            frame,
            self.digikey_secret_var,
            row=3,
            column=1,
            columnspan=2,
            sticky=tk.EW,
            padx=(6, 0),
            pady=4,
        )

        ttk.Label(frame, text="Mouser API Key:").grid(row=4, column=0, sticky=tk.W, pady=4)
        self._add_secret_entry(
            frame,
            self.mouser_key_var,
            row=4,
            column=1,
            columnspan=2,
            sticky=tk.EW,
            padx=(6, 0),
            pady=4,
        )

        ttk.Label(frame, text="Octopart Client ID:").grid(row=5, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.octopart_id_var).grid(
            row=5, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=4
        )

        ttk.Label(frame, text="Octopart Client Secret:").grid(row=6, column=0, sticky=tk.W, pady=4)
        self._add_secret_entry(
            frame,
            self.octopart_secret_var,
            row=6,
            column=1,
            columnspan=2,
            sticky=tk.EW,
            padx=(6, 0),
            pady=4,
        )
        frame.columnconfigure(1, weight=1)

    def _build_runtime_tab(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Default Workspace:").grid(row=0, column=0, sticky=tk.W, pady=5)
        ttk.Entry(frame, textvariable=self.workspace_var).grid(
            row=0, column=1, sticky=tk.EW, padx=(6, 6), pady=5
        )
        ttk.Button(frame, text="Browse...", command=self._browse_workspace).grid(
            row=0, column=2, sticky=tk.E, pady=5
        )

        ttk.Label(frame, text="Default Agent Phase:").grid(row=1, column=0, sticky=tk.W, pady=5)
        ttk.Combobox(
            frame,
            textvariable=self.phase_mode_var,
            values=list(VALID_PHASE_MODES),
            state="readonly",
        ).grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=5)

        ttk.Label(frame, text="Ollama Context (num_ctx):").grid(row=2, column=0, sticky=tk.W, pady=5)
        ttk.Entry(frame, textvariable=self.num_ctx_var).grid(
            row=2, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=5
        )

        ttk.Checkbutton(
            frame,
            text="Disable thinking traces (faster on 4 GB VRAM GPUs like GTX 1650)",
            variable=self.disable_thinking_var,
        ).grid(row=3, column=0, columnspan=3, sticky=tk.W, pady=4)

        ttk.Checkbutton(
            frame,
            text="Keep KiCad AI bubble & panel always on top",
            variable=self.always_on_top_var,
        ).grid(row=4, column=0, columnspan=3, sticky=tk.W, pady=4)

        ttk.Checkbutton(
            frame,
            text="Ask confirmation before file-modifying KiCad MCP tools",
            variable=self.confirm_edits_var,
        ).grid(row=5, column=0, columnspan=3, sticky=tk.W, pady=4)

        frame.columnconfigure(1, weight=1)

    def _reload_provider_dropdowns(self) -> None:
        choices = [pid for pid, _label in list_provider_choices(self.working)]
        self.active_combo["values"] = choices
        self.edit_combo["values"] = choices
        if self.active_provider_var.get() not in choices:
            self.active_provider_var.set("ollama")
        if self.edit_provider_var.get() not in choices:
            self.edit_provider_var.set(self.active_provider_var.get())

    def _find_provider_dict(self, provider_id: str) -> dict[str, Any] | None:
        if provider_id in self.working["providers"]:
            return self.working["providers"][provider_id]
        for item in self.working["custom_apis"]:
            if item["id"] == provider_id:
                return item
        return None

    def _load_provider_into_editor(self, provider_id: str) -> None:
        cfg = self._find_provider_dict(provider_id)
        if cfg is None:
            return
        self.prov_api_type_var.set(cfg.get("api_type", "ollama"))
        self.prov_base_url_var.set(cfg.get("base_url", ""))
        self.prov_api_key_var.set(cfg.get("api_key", ""))
        self.prov_model_var.set(cfg.get("model", ""))

    def _on_active_provider_selected(self, _event: Any = None) -> None:
        selected = self.active_provider_var.get().strip()
        if selected:
            self.working["active_provider"] = selected
            self.edit_provider_var.set(selected)
            self._load_provider_into_editor(selected)

    def _on_edit_provider_selected(self, _event: Any = None) -> None:
        selected = self.edit_provider_var.get().strip()
        if selected:
            self._load_provider_into_editor(selected)

    def _commit_provider_editor(self) -> bool:
        pid = self.edit_provider_var.get().strip()
        cfg = self._find_provider_dict(pid)
        if cfg is None:
            return False
        base_url = self.prov_base_url_var.get().strip()
        model = self.prov_model_var.get().strip()
        if not base_url:
            messagebox.showerror("Invalid Settings", "Base URL cannot be empty.", parent=self.win)
            return False
        if not model:
            messagebox.showerror("Invalid Settings", "Model name cannot be empty.", parent=self.win)
            return False
        cfg["api_type"] = self.prov_api_type_var.get().strip() or "openai_compatible"
        cfg["base_url"] = base_url
        cfg["api_key"] = self.prov_api_key_var.get()
        cfg["model"] = model
        self.status_var.set(f"Updated provider '{pid}' (click Save & Apply to persist).")
        return True

    def _test_current_provider(self) -> None:
        if not self._commit_provider_editor():
            return
        api_type = self.prov_api_type_var.get().strip()
        base_url = self.prov_base_url_var.get().strip()
        api_key = self.prov_api_key_var.get()
        allow_remote = bool(self.allow_online_var.get())
        self.status_var.set(f"Testing connection to {base_url}...")

        def _worker() -> None:
            try:
                res = test_provider_connection(
                    api_type=api_type,
                    base_url=base_url,
                    api_key=api_key,
                    allow_remote=allow_remote,
                )
                msg = str(res.get("detail") or "Connection succeeded.")
                self.win.after(0, lambda: self.status_var.set(msg))
                self.win.after(
                    0, lambda: messagebox.showinfo("Connection Test", msg, parent=self.win)
                )
            except Exception as exc:
                err = str(exc)
                self.win.after(0, lambda: self.status_var.set(f"Test failed: {err}"))
                self.win.after(
                    0, lambda: messagebox.showerror("Connection Failed", err, parent=self.win)
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_custom_list(self) -> None:
        self.custom_listbox.delete(0, tk.END)
        for item in self.working["custom_apis"]:
            self.custom_listbox.insert(
                tk.END,
                f"{item['name']}  [{item['api_type']}]  —  {item['base_url']}",
            )

    def _on_custom_selected(self, _event: Any = None) -> None:
        selection = self.custom_listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        customs = self.working["custom_apis"]
        if 0 <= idx < len(customs):
            item = customs[idx]
            self.custom_id_var.set(item["id"])
            self.custom_name_var.set(item["name"])
            self.custom_type_var.set(item["api_type"])
            self.custom_url_var.set(item["base_url"])
            self.custom_key_var.set(item["api_key"])
            self.custom_model_var.set(item["model"])

    def _clear_custom_form(self) -> None:
        self.custom_id_var.set("")
        self.custom_name_var.set("")
        self.custom_type_var.set("openai_compatible")
        self.custom_url_var.set("")
        self.custom_key_var.set("")
        self.custom_model_var.set("")

    def _save_custom_api(self) -> None:
        try:
            self.working = upsert_custom_api(
                self.working,
                name=self.custom_name_var.get(),
                base_url=self.custom_url_var.get(),
                api_type=self.custom_type_var.get(),
                api_key=self.custom_key_var.get(),
                model=self.custom_model_var.get(),
                profile_id=self.custom_id_var.get().strip() or None,
            )
        except ValueError as exc:
            messagebox.showerror("Custom API Error", str(exc), parent=self.win)
            return
        self._refresh_custom_list()
        self._reload_provider_dropdowns()
        self.status_var.set("Custom API added/updated (click Save & Apply to persist).")

    def _activate_custom_api(self) -> None:
        selection = self.custom_listbox.curselection()
        if not selection:
            messagebox.showinfo("Select API", "Select a custom API first.", parent=self.win)
            return
        item = self.working["custom_apis"][int(selection[0])]
        self.working["active_provider"] = item["id"]
        self.active_provider_var.set(item["id"])
        self.edit_provider_var.set(item["id"])
        self._load_provider_into_editor(item["id"])
        self.status_var.set(f"Active provider set to {item['name']} (click Save & Apply).")

    def _delete_custom_api(self) -> None:
        selection = self.custom_listbox.curselection()
        if not selection:
            return
        item = self.working["custom_apis"][int(selection[0])]
        self.working = remove_custom_api(self.working, item["id"])
        self._clear_custom_form()
        self._refresh_custom_list()
        self._reload_provider_dropdowns()
        self.active_provider_var.set(self.working["active_provider"])
        self.status_var.set(f"Removed custom API '{item['name']}'.")

    def _browse_lcsc_db(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.win,
            title="Select Offline LCSC/JLCPCB SQLite Database",
            filetypes=[("SQLite DB", "*.sqlite *.db *.sqlite3"), ("All files", "*.*")],
        )
        if chosen:
            self.lcsc_db_var.set(chosen)

    def _browse_workspace(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.win,
            title="Select Default KiCad Workspace Directory",
        )
        if chosen:
            self.workspace_var.set(chosen)

    def _save_and_close(self) -> None:
        if not self._commit_provider_editor():
            return
        self.working["allow_online_apis"] = bool(self.allow_online_var.get())
        self.working["active_provider"] = self.active_provider_var.get().strip() or "ollama"

        active_cfg = self._find_provider_dict(self.working["active_provider"])
        if (
            active_cfg is not None
            and not self.working["allow_online_apis"]
            and not is_loopback_url(str(active_cfg.get("base_url") or ""))
        ):
            messagebox.showwarning(
                "Offline Mode Guard",
                f"Active provider '{self.working['active_provider']}' uses a remote URL "
                f"({active_cfg.get('base_url')}).\n\n"
                "Check 'Allow Online / External APIs' or switch back to 'ollama' (localhost).",
                parent=self.win,
            )
            return

        self.working["connectors"] = {
            "lcsc_offline_db_path": self.lcsc_db_var.get().strip(),
            "digikey_client_id": self.digikey_id_var.get().strip(),
            "digikey_client_secret": self.digikey_secret_var.get(),
            "mouser_api_key": self.mouser_key_var.get(),
            "octopart_client_id": self.octopart_id_var.get().strip(),
            "octopart_client_secret": self.octopart_secret_var.get(),
        }
        try:
            num_ctx = int(self.num_ctx_var.get().strip() or "4096")
        except ValueError:
            messagebox.showerror(
                "Invalid Context Size",
                "Ollama Context (num_ctx) must be an integer (e.g. 4096 or 8192).",
                parent=self.win,
            )
            return

        self.working["runtime"] = {
            "default_workspace": self.workspace_var.get().strip(),
            "phase_mode": self.phase_mode_var.get().strip() or "auto",
            "num_ctx": num_ctx,
            "disable_thinking": bool(self.disable_thinking_var.get()),
            "always_on_top": bool(self.always_on_top_var.get()),
            "confirm_edits": bool(self.confirm_edits_var.get()),
        }

        final_settings = normalize_settings(self.working)
        self.on_save(final_settings)
        self.win.destroy()
