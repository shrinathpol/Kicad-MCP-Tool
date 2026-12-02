from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

# Enforce strict offline-first environment at process startup
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from PySide6.QtCore import QTimer

from kicad_mcp.ui.drawer_window import KiCadAIApp
from kicad_mcp.ui_panel import _acquire_single_instance, is_kicad_running

_KICAD_EXES = (
    Path(r"C:\Program Files\KiCad\10.0\bin\kicad.exe"),
    Path(r"C:\Program Files\KiCad\9.0\bin\kicad.exe"),
)


def _find_kicad_exe() -> Path | None:
    for cand in _KICAD_EXES:
        if cand.is_file():
            return cand
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="KiCadAI — Standalone PySide6 glassmorphic AI assistant for KiCad 10."
    )
    parser.add_argument("--workspace", help="Override KICAD_MCP_WORKSPACE.")
    parser.add_argument("--gguf", help="Optional local .gguf model path for in-process llama.cpp.")
    parser.add_argument("--expanded", action="store_true", help="Open directly into the glassmorphic side drawer.")
    parser.add_argument("--launch-kicad", action="store_true", help="Auto-launch KiCad 10 and monitor its process.")
    parser.add_argument("--install-plugin", action="store_true", help="Register KiCad 10 PCB Editor plugin and exit.")
    parser.add_argument("--no-kicad", action="store_true", help="Do not auto-launch KiCad 10.")
    parser.add_argument(
        "--stay-open",
        action="store_true",
        help="Keep KiCadAI open even after KiCad closes (by default it exits when KiCad closes).",
    )
    parser.add_argument(
        "--exit-on-kicad-close",
        action="store_true",
        help="Exit automatically when KiCad closes (default behavior unless --stay-open is set).",
    )
    args = parser.parse_args(argv)

    if args.install_plugin:
        plugin_dir = Path.home() / "Documents" / "KiCad" / "10.0" / "scripting" / "plugins"
        plugin_dir.mkdir(parents=True, exist_ok=True)
        exe_path = Path(sys.executable).resolve()
        loader = plugin_dir / "kicad_mcp_assistant_loader.py"
        loader.write_text(
            f'"""KiCad 10 PCB Editor ActionPlugin launcher for KiCadAI."""\n'
            f"import subprocess\nimport pcbnew\n\n"
            f"class KiCadAIAssistantPlugin(pcbnew.ActionPlugin):\n"
            f"    def defaults(self):\n"
            f'        self.name = "KiCad AI Assistant"\n'
            f'        self.category = "AI Assistant"\n'
            f'        self.description = "Open the glassmorphic KiCad AI drawer"\n'
            f"        self.show_toolbar_button = True\n\n"
            f"    def Run(self):\n"
            f"        subprocess.Popen([r\"{exe_path}\", \"--expanded\", \"--no-kicad\"], creationflags=getattr(subprocess, \"CREATE_NO_WINDOW\", 0))\n\n"
            f"KiCadAIAssistantPlugin().register()\n",
            encoding="utf-8",
        )
        return 0

    if not _acquire_single_instance():
        return 0

    if not args.no_kicad and not is_kicad_running():
        kicad = _find_kicad_exe()
        if kicad is not None:
            subprocess.Popen([str(kicad)], cwd=str(kicad.parent))

    if not args.workspace and not os.environ.get("KICAD_MCP_WORKSPACE"):
        for cand in (
            Path.home() / "Documents" / "KiCad" / "10.0" / "projects",
            Path.home() / "Documents" / "KiCad",
            Path.home() / "KiCadProjects",
        ):
            if cand.is_dir():
                args.workspace = str(cand)
                break
        if not args.workspace:
            fallback_ws = Path.home() / "Documents" / "KiCad" / "10.0" / "projects"
            fallback_ws.mkdir(parents=True, exist_ok=True)
            args.workspace = str(fallback_ws)

    app = KiCadAIApp(
        workspace=args.workspace,
        start_expanded=bool(args.expanded),
        gguf_path=args.gguf,
    )

    if not args.stay_open:
        saw_kicad = {"seen": is_kicad_running()}

        def _watch() -> None:
            running = is_kicad_running()
            if running:
                saw_kicad["seen"] = True
            elif saw_kicad["seen"]:
                app.shutdown()

        timer = QTimer()
        timer.timeout.connect(_watch)
        timer.start(2000)
        app._kicad_watch_timer = timer  # type: ignore[attr-defined]

    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
