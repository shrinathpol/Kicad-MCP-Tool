from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from kicad_mcp.ui_panel import is_kicad_running, main as ui_main

_KICAD_CANDIDATES = (
    Path(r"C:\Program Files\KiCad\10.0\bin\kicad.exe"),
    Path(r"C:\Program Files\KiCad\9.0\bin\kicad.exe"),
)


def _find_kicad_exe() -> Path | None:
    for cand in _KICAD_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def _install_plugin_for_exe() -> None:
    exe_path = Path(sys.executable).resolve()
    plugin_dir = Path.home() / "Documents" / "KiCad" / "10.0" / "scripting" / "plugins"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    loader = plugin_dir / "kicad_mcp_assistant_loader.py"
    code = f'''"""KiCad 10 PCB Editor ActionPlugin launcher for KiCad AI Assistant."""
import subprocess
import pcbnew


class KiCadAIAssistantPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "KiCad AI Assistant (Offline)"
        self.category = "AI Assistant"
        self.description = "Launch the floating KiCad AI Assistant panel"
        self.show_toolbar_button = True

    def Run(self):
        subprocess.Popen(
            [r"{exe_path}", "--expanded"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


KiCadAIAssistantPlugin().register()
'''
    loader.write_text(code, encoding="utf-8")


def main() -> None:
    args = list(sys.argv[1:])
    if "--install-plugin" in args:
        _install_plugin_for_exe()
        return

    if "--launch-kicad" in args:
        args.remove("--launch-kicad")
        if not is_kicad_running():
            kicad_exe = _find_kicad_exe()
            if kicad_exe is not None:
                subprocess.Popen([str(kicad_exe)], cwd=str(kicad_exe.parent))
        if "--watch-kicad" not in args:
            args.append("--watch-kicad")
        if "--exit-on-kicad-close" not in args:
            args.append("--exit-on-kicad-close")

    if "--workspace" not in args and not os.environ.get("KICAD_MCP_WORKSPACE"):
        default_ws = Path.home() / "Documents" / "KiCad"
        if default_ws.is_dir():
            args.extend(["--workspace", str(default_ws)])

    ui_main(args)


if __name__ == "__main__":
    main()
