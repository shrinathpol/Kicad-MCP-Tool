# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "profiles"), "profiles"),
    (str(ROOT / "models" / "Modelfile.kicad-offline"), "models"),
    (str(ROOT / "kicad_plugin"), "kicad_plugin"),
    (str(ROOT / "installer" / "kicad_ai_icon.ico"), "installer"),
]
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

# Exclude heavy optional ML/training packages so the installer stays compact (~40-60 MB)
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
    "numpy",
    "pytest",
    "IPython",
    "jupyter",
]

a = Analysis(
    [str(ROOT / "installer" / "launcher_entry.py")],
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
    name="KiCad-AI-Assistant",
    icon=str(ROOT / "installer" / "kicad_ai_icon.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="KiCad-AI-Assistant",
)
