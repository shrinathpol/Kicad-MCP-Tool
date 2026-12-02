# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "profiles"), "profiles"),
    (str(ROOT / "models" / "Modelfile.kicad-offline"), "models"),
    (str(ROOT / "kicad_plugin"), "kicad_plugin"),
]
gguf = ROOT / "models" / "kicad-offline.gguf"
if gguf.is_file():
    datas.append((str(gguf), "models"))
datas += collect_data_files("pypdfium2_raw")
datas += collect_data_files("kipy")

hiddenimports = (
    collect_submodules("kicad_mcp")
    + collect_submodules("kipy")
    + collect_submodules("pynng")
    + collect_submodules("kicad_sch_api")
    + collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli"))
    + collect_submodules("networkx")
    + ["pypdfium2", "PIL.Image", "pydantic", "anyio._backends._asyncio"]
)

# Prune heavy ML training libs, unused Qt modules, and GPL-3.0 tools (isolated via subprocess only)
excludes = [
    "torch",
    "torchvision",
    "torchaudio",
    "transformers",
    "accelerate",
    "bitsandbytes",
    "datasets",
    "peft",
    "scipy",
    "matplotlib",
    "pandas",
    "pytest",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "KicadModTree",
]

a = Analysis(
    [str(ROOT / "src" / "kicad_mcp" / "standalone_app.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="KiCadAI",
    icon=str(ROOT / "assets" / "kicad_ai.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="KiCadAI",
)
