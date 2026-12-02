"""Launch KiCad 10 together with the floating KiCad AI bubble (no Windows login background process)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    kicad_exe = Path(os.environ.get("KICAD_INSTALL_DIR", r"C:\Program Files\KiCad\10.0")) / "bin" / "kicad.exe"
    pythonw = repo_root / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        pythonw = Path(sys.executable)

    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0

    if kicad_exe.is_file():
        subprocess.Popen([str(kicad_exe), *sys.argv[1:]], close_fds=True, creationflags=flags)

    subprocess.Popen(
        [
            str(pythonw),
            "-m",
            "kicad_mcp.ui_panel",
            "--watch-kicad",
            "--exit-on-kicad-close",
            "--model",
            "kicad-offline",
            "--workspace",
            str(repo_root / "projects"),
        ],
        cwd=str(repo_root),
        close_fds=True,
        creationflags=flags,
    )


if __name__ == "__main__":
    main()
