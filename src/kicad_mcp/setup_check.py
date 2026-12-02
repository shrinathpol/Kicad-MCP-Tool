from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

from .core import workspace_root
from .ipc_bridge import get_ipc_client
from .layout_engine import _find_local_freerouting_jar
from .ollama_chat import DEFAULT_OLLAMA_HOST, list_ollama_models
from .verification_engine import _find_kicad_cli_path, _find_ngspice_dll


def discover_projects(ws: Path | None = None) -> list[str]:
    """Return sorted project folder names inside the workspace containing a KiCad project/schematic."""
    root = ws or workspace_root()
    if not root.is_dir():
        return []
    scan_root = (root / "projects") if (root / "projects").is_dir() and not any(
        (c / f"{c.name}.kicad_pro").is_file() for c in root.iterdir() if c.is_dir()
    ) else root
    found: list[str] = []
    for child in sorted(scan_root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if (child / f"{child.name}.kicad_pro").is_file() or (
            child / f"{child.name}.kicad_sch"
        ).is_file():
            found.append(child.name)
    return found


def run_setup_diagnostics(ollama_host: str = DEFAULT_OLLAMA_HOST) -> dict[str, Any]:
    """Run fast local readiness checks for KiCad 10, ngspice, kipy IPC, Ollama, and shortcuts."""
    checks: list[dict[str, Any]] = []

    cli = _find_kicad_cli_path()
    checks.append(
        {
            "id": "kicad_cli",
            "label": "KiCad 10 CLI",
            "ok": bool(cli),
            "detail": cli or "Not found. Install KiCad 10 in C:\\Program Files\\KiCad\\10.0.",
        }
    )

    ngspice = _find_ngspice_dll()
    checks.append(
        {
            "id": "ngspice",
            "label": "Bundled ngspice (SPICE Sim)",
            "ok": bool(ngspice),
            "detail": str(ngspice) if ngspice else "ngspice.dll not found in KiCad bin.",
        }
    )

    ipc = get_ipc_client().get_status(timeout_ms=600)
    checks.append(
        {
            "id": "kicad_ipc",
            "label": "KiCad 10 Live IPC API (kipy)",
            "ok": bool(ipc.get("connected")),
            "optional": True,
            "detail": (
                f"Live connected ({ipc.get('kicad_version')})"
                if ipc.get("connected")
                else "Installed; enable 'Preferences -> Plugins -> Enable KiCad API' inside KiCad 10 for live editing."
            ),
        }
    )

    try:
        models = list_ollama_models(host=ollama_host, timeout=3.0)
        names = [str(m.get("name") or "") for m in models if m.get("name")]
        has_kicad = any(n.startswith("kicad-offline") or n.startswith("qwen3.5") for n in names)
        checks.append(
            {
                "id": "ollama",
                "label": "Local Offline AI (Ollama)",
                "ok": len(names) > 0,
                "detail": (
                    f"Running at {ollama_host} ({len(names)} models; kicad-offline ready={has_kicad})"
                    if names
                    else f"Ollama reachable at {ollama_host}, but no models pulled yet."
                ),
            }
        )
    except Exception as exc:
        checks.append(
            {
                "id": "ollama",
                "label": "Local Offline AI (Ollama)",
                "ok": False,
                "detail": f"Not reachable at {ollama_host} ({exc}). Start Ollama or choose an API in Settings.",
            }
        )

    jar = _find_local_freerouting_jar()
    checks.append(
        {
            "id": "freerouting",
            "label": "Offline Autorouter (Freerouting JAR)",
            "ok": bool(jar),
            "optional": True,
            "detail": str(jar) if jar else "Optional: run scripts\\install_freerouting.ps1 to download.",
        }
    )

    plugin_loader = (
        Path.home()
        / "Documents"
        / "KiCad"
        / "10.0"
        / "scripting"
        / "plugins"
        / "kicad_mcp_assistant_loader.py"
    )
    checks.append(
        {
            "id": "kicad_plugin",
            "label": "KiCad 10 PCB Editor Plugin",
            "ok": plugin_loader.is_file(),
            "optional": True,
            "detail": str(plugin_loader) if plugin_loader.is_file() else "Not installed yet (click Install Shortcuts/Plugin).",
        }
    )

    desktop_candidates = [
        Path.home() / "OneDrive" / "Desktop" / "KiCad 10 + AI Assistant.lnk",
        Path.home() / "Desktop" / "KiCad 10 + AI Assistant.lnk",
    ]
    found_shortcut = next((p for p in desktop_candidates if p.is_file()), None)
    checks.append(
        {
            "id": "desktop_shortcut",
            "label": "Desktop Launcher (KiCad 10 + AI Assistant)",
            "ok": bool(found_shortcut),
            "optional": True,
            "detail": str(found_shortcut) if found_shortcut else "Not created yet (click Install Shortcuts/Plugin).",
        }
    )

    required_ok = all(c["ok"] for c in checks if not c.get("optional"))
    return {
        "ready": required_ok,
        "workspace": str(workspace_root()),
        "projects_found": discover_projects(),
        "checks": checks,
    }


def install_kicad_plugin_and_shortcuts(repo_root: Path | None = None) -> dict[str, Any]:
    """Install the KiCad 10 ActionPlugin loader and Desktop/Start Menu launcher shortcuts on Windows."""
    root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    plugin_src = root / "kicad_plugin"
    launcher = plugin_src / "launch_kicad_with_ai.pyw"
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        pythonw = Path(sys.executable)

    # 1. Install KiCad 10 scripting plugin loader
    plugin_dir = Path.home() / "Documents" / "KiCad" / "10.0" / "scripting" / "plugins"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    loader_path = plugin_dir / "kicad_mcp_assistant_loader.py"
    loader_code = (
        "import sys\n"
        f"PLUGIN_DIR = r'{plugin_src}'\n"
        "if PLUGIN_DIR not in sys.path:\n"
        "    sys.path.insert(0, PLUGIN_DIR)\n"
        "import kicad_mcp_assistant_plugin  # noqa: F401\n"
    )
    loader_path.write_text(loader_code, encoding="utf-8")

    created_shortcuts: list[str] = []
    if sys.platform == "win32" and launcher.is_file():
        icon = r"C:\Program Files\KiCad\10.0\bin\kicad.exe,0"
        appdata = os.environ.get("APPDATA", "")
        targets: list[Path] = []
        if appdata:
            targets.append(
                Path(appdata)
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
                / "KiCad 10 + AI Assistant.lnk"
            )
        onedrive_desk = Path.home() / "OneDrive" / "Desktop"
        desk = onedrive_desk if onedrive_desk.is_dir() else (Path.home() / "Desktop")
        if desk.is_dir():
            targets.append(desk / "KiCad 10 + AI Assistant.lnk")

        for lnk in targets:
            ps = (
                "$ws = New-Object -ComObject WScript.Shell; "
                f"$sc = $ws.CreateShortcut('{lnk}'); "
                f"$sc.TargetPath = '{pythonw}'; "
                f"$sc.Arguments = '\"{launcher}\"'; "
                f"$sc.WorkingDirectory = '{root}'; "
                f"$sc.IconLocation = '{icon}'; "
                "$sc.Description = 'Launch KiCad 10 with floating KiCad AI Assistant (exits when KiCad closes)'; "
                "$sc.Save()"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and lnk.is_file():
                created_shortcuts.append(str(lnk))

    return {
        "ok": True,
        "plugin_loader": str(loader_path),
        "shortcuts": created_shortcuts,
    }


def main() -> None:
    report = run_setup_diagnostics()
    print(f"KiCad MCP Setup Health Check (workspace={report['workspace']})")
    print("-" * 64)
    for item in report["checks"]:
        badge = "[OK]  " if item["ok"] else ("[OPT] " if item.get("optional") else "[MISS]")
        print(f"{badge} {item['label']}: {item['detail']}")
    print("-" * 64)
    print(f"Discovered projects ({len(report['projects_found'])}): {', '.join(report['projects_found']) or '(none yet)'}")


if __name__ == "__main__":
    main()
