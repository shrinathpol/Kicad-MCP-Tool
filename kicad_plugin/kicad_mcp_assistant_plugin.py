"""KiCad 10 pcbnew ActionPlugin to launch the local offline KiCad MCP floating panel."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import pcbnew  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - only available inside KiCad Python
    pcbnew = None


def derive_project_context(board_path: str) -> tuple[str | None, str | None]:
    """Return (workspace_dir, project_name) derived from an open .kicad_pcb path."""
    cleaned = board_path.strip()
    if not cleaned:
        return None, None
    pcb_file = Path(cleaned).expanduser().resolve()
    project_dir = pcb_file.parent
    workspace_dir = project_dir.parent
    return str(workspace_dir), pcb_file.stem


def _resolve_repo_root(repo_root: Path | None = None) -> Path:
    if repo_root is not None:
        return repo_root
    env_repo = os.environ.get("KICAD_MCP_REPO")
    if env_repo and Path(env_repo).is_dir():
        return Path(env_repo)
    return Path(__file__).resolve().parents[1]


def find_python_executable(repo_root: Path | None = None) -> str:
    """Locate the Python interpreter configured with kicad-mcp."""
    configured = os.environ.get("KICAD_MCP_PYTHON")
    if configured and Path(configured).is_file():
        return configured

    root = _resolve_repo_root(repo_root)
    for candidate in (
        root / ".venv" / "Scripts" / "pythonw.exe",
        root / ".venv" / "Scripts" / "python.exe",
        root / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)

    return shutil.which("pythonw") or shutil.which("python") or sys.executable


def build_launch_command(
    board_path: str = "",
    repo_root: Path | None = None,
) -> list[str]:
    """Build the command line used to launch kicad_mcp.ui_panel."""
    python_exe = find_python_executable(repo_root=repo_root)
    command = [python_exe, "-m", "kicad_mcp.ui_panel", "--watch-kicad", "--exit-on-kicad-close"]
    workspace_dir, project_name = derive_project_context(board_path)
    if workspace_dir:
        command.extend(["--workspace", workspace_dir])
    if project_name:
        command.extend(["--project", project_name])
    return command


def launch_assistant(board_path: str = "") -> subprocess.Popen[bytes]:
    """Spawn the floating KiCad MCP assistant window in a detached process."""
    repo_root = _resolve_repo_root()
    command = build_launch_command(board_path=board_path, repo_root=repo_root)
    env = os.environ.copy()
    repo_src = str(repo_root / "src")
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{repo_src}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else repo_src
    )
    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    return subprocess.Popen(
        command,
        env=env,
        close_fds=True,
        creationflags=creationflags,
    )


if pcbnew is not None:  # pragma: no cover - KiCad GUI entry point

    class KiCadMCPAssistantPlugin(pcbnew.ActionPlugin):
        """ActionPlugin menu entry inside KiCad PCB Editor."""

        def defaults(self) -> None:
            self.name = "KiCad MCP Assistant"
            self.category = "AI Assistant"
            self.description = (
                "Launch the local offline KiCad MCP floating chat panel"
            )
            self.show_toolbar_button = False

        def Run(self) -> None:
            board = pcbnew.GetBoard()
            board_path = board.GetFileName() if board is not None else ""
            launch_assistant(board_path=board_path)

    KiCadMCPAssistantPlugin().register()
    try:
        launch_assistant()
    except Exception:
        pass
