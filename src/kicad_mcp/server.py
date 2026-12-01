from __future__ import annotations

import csv
import contextlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import kicad_sch_api as ksa
from mcp.server.fastmcp import FastMCP

from .core import compliance_questions, empty_board_text, project_path, workspace_root


mcp = FastMCP(
    "kicad-mcp",
    instructions=(
        "You are assisting with KiCad 10 designs. Before design work, gather the "
        "user's functional, electrical, mechanical, manufacturing, and target-market "
        "requirements. If market or standards context is missing, call "
        "review_compliance and ask the user its questions before making "
        "standards-sensitive decisions. Use ERC/DRC results to iterate, but never "
        "claim regulatory or EMC certification from these checks. A placed, "
        "unrouted board is not ready for fabrication."
    ),
)
_TARGET_KICAD_MAJOR = 10


def _project_files(project_name: str) -> tuple[Path, Path, Path]:
    folder = project_path(project_name)
    return (
        folder / f"{project_name}.kicad_pro",
        folder / f"{project_name}.kicad_sch",
        folder / f"{project_name}.kicad_pcb",
    )


def _load_schematic(project_name: str) -> Any:
    _, schematic, _ = _project_files(project_name)
    if not schematic.is_file():
        raise FileNotFoundError(f"Schematic does not exist: {schematic}")
    with contextlib.redirect_stdout(sys.stderr):
        return ksa.load_schematic(str(schematic))


def _save_schematic(schematic_object: Any, path: Path) -> None:
    with contextlib.redirect_stdout(sys.stderr):
        schematic_object.save(str(path))
    content = path.read_text(encoding="utf-8")
    if not re.search(r'\(generator\s+"[^"]+"\)', content):
        raise RuntimeError("Schematic serializer produced an unexpected generator.")
    content = re.sub(
        r'\(generator\s+"[^"]+"\)',
        '(generator "kicad-mcp")',
        content,
        count=1,
    )
    content = re.sub(r'\n\s*\(generator_version "[^"]+"\)', "", content)
    content = re.sub(
        r'\(project\s+"[^"]+"',
        f'(project "{path.stem}"',
        content,
    )
    _atomic_text_write(path, content)


def _require_kicad_cli() -> str:
    executable = shutil.which("kicad-cli")
    if not executable:
        raise RuntimeError(
            "kicad-cli was not found on PATH. Install KiCad 10.x and add its CLI "
            "directory to PATH before requesting native ERC/DRC checks or exports."
        )
    version = subprocess.run(
        [executable, "version"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    match = re.search(r"\b(\d+)\.\d+", version.stdout)
    if version.returncode != 0 or not match or int(match.group(1)) != _TARGET_KICAD_MAJOR:
        found = version.stdout.strip() or version.stderr.strip() or "unknown"
        raise RuntimeError(
            f"KiCad {_TARGET_KICAD_MAJOR}.x is required for native checks; "
            f"detected {found}."
        )
    return executable


def _find_kicad_python() -> str | None:
    configured = os.environ.get("KICAD_PYTHON")
    if configured:
        python = Path(configured).expanduser()
        if not python.is_file():
            raise FileNotFoundError(f"KICAD_PYTHON does not exist: {python}")
        return str(python.resolve())

    cli = shutil.which("kicad-cli")
    if cli:
        cli_directory = Path(cli).resolve().parent
        for name in ("python.exe", "python"):
            candidate = cli_directory / name
            if candidate.is_file():
                return str(candidate)
    if importlib.util.find_spec("pcbnew") is not None:
        return sys.executable
    return None


def _run_pcbnew(request: dict[str, object]) -> dict[str, object]:
    python = _find_kicad_python()
    if not python:
        raise RuntimeError(
            "KiCad's pcbnew Python API was not found. Put KiCad 10's bin folder "
            "on PATH or set KICAD_PYTHON to KiCad's bundled python.exe."
        )
    bridge = Path(__file__).with_name("pcbnew_bridge.py")
    result = subprocess.run(
        [python, str(bridge)],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "KiCad pcbnew operation failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return json.loads(result.stdout)


def _schematic_netlist(project_name: str) -> dict[str, dict[str, object]]:
    _, schematic_path, _ = _project_files(project_name)
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-netlist-") as temp_dir:
        netlist_path = Path(temp_dir) / "netlist.xml"
        result = _run_cli(
            [
                "sch",
                "export",
                "netlist",
                "--format",
                "kicadxml",
                "--output",
                str(netlist_path),
                str(schematic_path),
            ]
        )
        if not result["success"]:
            raise RuntimeError(
                "KiCad could not export the schematic netlist. "
                f"{result['stderr'] or result['stdout']}"
            )
        report = result["report"]
        if not isinstance(report, str):
            raise RuntimeError("KiCad returned an invalid schematic netlist report.")

    root = ET.fromstring(report)
    components: dict[str, dict[str, object]] = {}
    for component in root.findall("./components/comp"):
        reference = component.get("ref")
        if not reference:
            continue
        components[reference] = {
            "value": component.findtext("value", default=""),
            "footprint": component.findtext("footprint", default=""),
            "nets": {},
        }

    for net in root.findall("./nets/net"):
        net_name = net.get("name")
        if not net_name:
            continue
        for node in net.findall("node"):
            reference = node.get("ref")
            pin = node.get("pin")
            if not reference or not pin or reference not in components:
                continue
            nets = components[reference]["nets"]
            if isinstance(nets, dict):
                nets[pin] = net_name
    return components


def _run_cli(
    arguments: list[str],
    timeout_seconds: int = 120,
    capture_report: bool = True,
) -> dict[str, object]:
    executable = _require_kicad_cli()
    result = subprocess.run(
        [executable, *arguments],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    return {
        "command": [executable, *arguments],
        "exit_code": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
        "report": (
            _read_cli_report(arguments, required=result.returncode == 0)
            if capture_report
            else None
        ),
        "success": result.returncode == 0,
    }


def _read_cli_report(arguments: list[str], required: bool) -> object | None:
    if "--output" not in arguments:
        return None
    output_index = arguments.index("--output") + 1
    report_path = Path(arguments[output_index])
    if not report_path.is_file():
        if required:
            raise RuntimeError(
                f"KiCad returned success but did not create its report: {report_path}"
            )
        return None
    if report_path.suffix.lower() == ".json":
        return json.loads(report_path.read_text(encoding="utf-8"))
    return report_path.read_text(encoding="utf-8")


def _validate_reference(reference: str) -> None:
    if not re.fullmatch(r"[A-Za-z]{1,5}[0-9]{1,5}[A-Za-z]?", reference):
        raise ValueError("Reference must look like R1, U2, J3, or C10.")


def _validate_coordinates(*values: float) -> None:
    if any(not math.isfinite(value) or abs(value) > 10000 for value in values):
        raise ValueError("Coordinates and angles must be finite and within 10,000.")


def _atomic_text_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as stream:
        temporary = Path(stream.name)
        stream.write(text)
    try:
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


@mcp.tool()
def get_kicad_status() -> dict[str, object]:
    """Report available KiCad CLI, Python pcbnew API, and workspace configuration."""
    cli = shutil.which("kicad-cli")
    version: str | None = None
    if cli:
        result = subprocess.run(
            [cli, "version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if result.returncode == 0:
            version = result.stdout.strip()
    major_match = re.search(r"\b(\d+)\.\d+", version or "")
    major = int(major_match.group(1)) if major_match else None
    pcbnew_python = _find_kicad_python()
    return {
        "kicad_cli": cli,
        "kicad_version": version,
        "target_kicad_major": _TARGET_KICAD_MAJOR,
        "native_checks_supported": major == _TARGET_KICAD_MAJOR,
        "pcbnew_available": pcbnew_python is not None,
        "pcbnew_python": pcbnew_python,
        "workspace": str(workspace_root()),
        "ai_provider_neutral": True,
        "note": "The MCP client supplies the AI model; this server does not require "
        "provider-specific API keys.",
    }


@mcp.tool()
def search_symbols(query: str, max_results: int = 30) -> dict[str, object]:
    """Search installed KiCad 10 symbol libraries for IDs usable by add_component."""
    if not query.strip():
        raise ValueError("Search query must not be empty.")
    if not 1 <= max_results <= 100:
        raise ValueError("max_results must be between 1 and 100.")
    directories: list[Path] = []
    for env_name in ("KICAD_SYMBOL_DIR", "KICAD10_SYMBOL_DIR"):
        value = os.environ.get(env_name)
        if value:
            directories.append(Path(value).expanduser())
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    directories.extend(
        [
            program_files / "KiCad" / "10.0" / "share" / "kicad" / "symbols",
            program_files / "KiCad" / "10.1" / "share" / "kicad" / "symbols",
        ]
    )
    libraries = sorted(
        {
            library.resolve()
            for directory in directories
            if directory.is_dir()
            for library in directory.glob("*.kicad_sym")
        }
    )
    if not libraries:
        raise RuntimeError(
            "No KiCad symbol libraries were found. Set KICAD_SYMBOL_DIR to KiCad "
            "10's symbols directory."
        )

    needle = query.casefold()
    matches: list[str] = []
    for library in libraries:
        try:
            content = library.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise RuntimeError(
                f"Symbol library is not valid UTF-8: {library}"
            ) from error
        prefix = library.name.removesuffix(".kicad_sym")
        depth = 0
        in_string = False
        escaped = False
        symbol_names: list[str] = []
        index = 0
        while index < len(content):
            char = content[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                index += 1
                continue
            if char == '"':
                in_string = True
                index += 1
                continue
            if char == "(":
                if depth == 1:
                    match = re.match(r'\(\s*symbol\s+"([^"]+)"', content[index:])
                    if match:
                        symbol_names.append(match.group(1))
                depth += 1
            elif char == ")":
                depth -= 1
            index += 1
        for symbol_name in symbol_names:
            symbol_id = f"{prefix}:{symbol_name}"
            if needle in symbol_id.casefold():
                matches.append(symbol_id)
                if len(matches) >= max_results:
                    return {"query": query, "symbols": matches, "truncated": True}
    return {"query": query, "symbols": matches, "truncated": False}


@mcp.tool()
def create_project(
    project_name: str,
    width_mm: float = 50.0,
    height_mm: float = 35.0,
    overwrite: bool = False,
) -> dict[str, str]:
    """Create a KiCad project, empty schematic, and starter PCB inside the workspace."""
    if not math.isfinite(width_mm) or not math.isfinite(height_mm):
        raise ValueError("Board dimensions must be finite values.")
    folder = project_path(project_name)
    pro, schematic, board = _project_files(project_name)
    targets = [pro, schematic, board]
    existing = [str(path) for path in targets if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Refusing to overwrite existing project files. Set overwrite=true "
            "only when replacement is intentional: " + ", ".join(existing)
        )
    if any(path.exists() and not path.is_file() for path in targets):
        raise IsADirectoryError("A project file path is occupied by a non-file.")

    folder.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(
            prefix=f".{project_name}.staging-", dir=workspace_root()
        ) as temp_dir:
            staging = Path(temp_dir)
            staged_pro = staging / pro.name
            staged_schematic = staging / schematic.name
            staged_board = staging / board.name
            _atomic_text_write(staged_pro, "{}\n")
            with contextlib.redirect_stdout(sys.stderr):
                sch = ksa.create_schematic(project_name)
            _save_schematic(sch, staged_schematic)
            _atomic_text_write(staged_board, empty_board_text(width_mm, height_mm))

            backups: dict[Path, Path] = {}
            committed: list[Path] = []
            try:
                for index, (staged, target) in enumerate(
                    zip(
                        (staged_pro, staged_schematic, staged_board),
                        targets,
                    )
                ):
                    if target.exists():
                        backup = staging / f"backup-{index}"
                        os.replace(target, backup)
                        backups[target] = backup
                    os.replace(staged, target)
                    committed.append(target)
            except Exception:
                for target in reversed(committed):
                    target.unlink(missing_ok=True)
                for target, backup in backups.items():
                    if backup.exists():
                        os.replace(backup, target)
                raise
    except Exception:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        raise

    return {
        "project_directory": str(folder),
        "project_file": str(pro),
        "schematic_file": str(schematic),
        "board_file": str(board),
        "note": "The board is an unrouted outline only. Assign footprints, connect "
        "nets, and pass DRC before fabrication.",
    }


@mcp.tool()
def add_component(
    project_name: str,
    lib_id: str,
    reference: str,
    value: str,
    x_mm: float,
    y_mm: float,
    footprint: str = "",
) -> dict[str, str]:
    """Add a KiCad library symbol to the schematic at the given millimeter position."""
    _validate_reference(reference)
    _validate_coordinates(x_mm, y_mm)
    if not lib_id or ":" not in lib_id:
        raise ValueError("lib_id must use KiCad's 'Library:Symbol' format.")
    if not value.strip():
        raise ValueError("Component value must not be empty.")
    schematic = _load_schematic(project_name)
    if any(item.reference == reference for item in schematic.components):
        raise ValueError(f"Reference {reference} already exists in this schematic.")
    component = schematic.components.add(
        lib_id=lib_id,
        reference=reference,
        value=value,
        position=(x_mm, y_mm),
        footprint=footprint,
    )
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "reference": component.reference,
        "lib_id": lib_id,
        "value": component.value,
        "footprint": footprint,
        "schematic_file": str(path),
    }


@mcp.tool()
def connect_component_pins(
    project_name: str,
    reference_a: str,
    pin_a: str,
    reference_b: str,
    pin_b: str,
) -> dict[str, str]:
    """Connect two symbol pins with a schematic wire."""
    schematic = _load_schematic(project_name)
    schematic.add_wire_between_pins(reference_a, pin_a, reference_b, pin_b)
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "connected": f"{reference_a}.{pin_a} -> {reference_b}.{pin_b}",
        "schematic_file": str(path),
    }


@mcp.tool()
def mark_pin_no_connect(
    project_name: str, reference: str, pin_number: str
) -> dict[str, str]:
    """Place KiCad's no-connect marker at a specific component pin."""
    schematic = _load_schematic(project_name)
    position = schematic.get_component_pin_position(reference, pin_number)
    if position is None:
        raise ValueError(f"Pin {reference}.{pin_number} was not found.")
    if schematic.no_connects.find_at_position((position.x, position.y)):
        raise ValueError(f"Pin {reference}.{pin_number} is already marked no-connect.")
    schematic.no_connects.add(position=(position.x, position.y))
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "pin": f"{reference}.{pin_number}",
        "schematic_file": str(path),
    }


@mcp.tool()
def label_component_pin(
    project_name: str, reference: str, pin_number: str, label: str
) -> dict[str, str]:
    """Place a schematic net label directly on a component pin."""
    if not label.strip():
        raise ValueError("Label must not be empty.")
    schematic = _load_schematic(project_name)
    position = schematic.get_component_pin_position(reference, pin_number)
    if position is None:
        raise ValueError(f"Pin {reference}.{pin_number} was not found.")
    schematic.add_label(label, position=(position.x, position.y))
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "pin": f"{reference}.{pin_number}",
        "label": label,
        "schematic_file": str(path),
    }


@mcp.tool()
def add_net_label(
    project_name: str, label: str, x_mm: float, y_mm: float
) -> dict[str, str]:
    """Place a local net label on the schematic."""
    _validate_coordinates(x_mm, y_mm)
    if not label.strip():
        raise ValueError("Label must not be empty.")
    schematic = _load_schematic(project_name)
    schematic.add_label(label, position=(x_mm, y_mm))
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {"label": label, "schematic_file": str(path)}


@mcp.tool()
def export_bom(project_name: str, output_name: str = "bom.csv") -> dict[str, object]:
    """Export a CSV bill of materials from the schematic."""
    if Path(output_name).name != output_name or not output_name.lower().endswith(".csv"):
        raise ValueError("output_name must be a plain CSV filename.")
    schematic = _load_schematic(project_name)
    folder = project_path(project_name)
    output = folder / output_name
    if output.exists():
        raise FileExistsError(
            f"BOM output already exists; choose a different name: {output}"
        )
    rows = []
    for component in schematic.components:
        rows.append(
            {
                "Reference": component.reference,
                "Value": component.value,
                "Library ID": component.lib_id,
                "Footprint": component.footprint or "",
            }
        )
    with output.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["Reference", "Value", "Library ID", "Footprint"]
        )
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["Reference"]))
    return {"bom_file": str(output), "component_count": len(rows)}


@mcp.tool()
def place_footprint(
    project_name: str,
    footprint_id: str,
    reference: str,
    x_mm: float,
    y_mm: float,
    rotation_degrees: float = 0,
) -> dict[str, str]:
    """Place a schematic-matched footprint and assign its KiCad netlist pad nets."""
    _validate_reference(reference)
    _validate_coordinates(x_mm, y_mm, rotation_degrees)
    if ":" not in footprint_id:
        raise ValueError("footprint_id must use 'LibraryNickname:FootprintName'.")
    _, _, board_path = _project_files(project_name)
    if not board_path.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board_path}")
    components = _schematic_netlist(project_name)
    component = components.get(reference)
    if component is None:
        raise ValueError(f"Reference {reference} does not exist in the schematic.")
    schematic_footprint = component["footprint"]
    if not isinstance(schematic_footprint, str) or not schematic_footprint:
        raise ValueError(
            f"Set a footprint for {reference} in the schematic before PCB placement."
        )
    if footprint_id != schematic_footprint:
        raise ValueError(
            f"Footprint {footprint_id} does not match the schematic footprint "
            f"for {reference}: {schematic_footprint}."
        )
    net_assignments = component["nets"]
    if not isinstance(net_assignments, dict):
        raise RuntimeError(f"KiCad returned invalid pad-net data for {reference}.")
    footprint_root_value = os.environ.get("KICAD_FOOTPRINT_ROOT")
    if not footprint_root_value:
        raise RuntimeError(
            "Set KICAD_FOOTPRINT_ROOT to KiCad's footprints directory "
            "(the directory containing *.pretty libraries)."
        )
    library, name = footprint_id.split(":", 1)
    root = Path(footprint_root_value).resolve()
    library_path = (root / f"{library}.pretty").resolve()
    if library_path.parent != root or not library_path.is_dir():
        raise FileNotFoundError(f"Footprint library not found: {library_path}")
    return _run_pcbnew(
        {
            "operation": "place_footprint",
            "board_path": str(board_path),
            "library_path": str(library_path),
            "footprint_id": footprint_id,
            "footprint_name": name,
            "reference": reference,
            "value": str(component["value"]),
            "net_assignments": net_assignments,
            "x_mm": x_mm,
            "y_mm": y_mm,
            "rotation_degrees": rotation_degrees,
        }
    )


@mcp.tool()
def run_erc(project_name: str) -> dict[str, object]:
    """Run KiCad's native schematic Electrical Rules Checker (ERC)."""
    _, schematic, _ = _project_files(project_name)
    if not schematic.is_file():
        raise FileNotFoundError(f"Schematic does not exist: {schematic}")
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-erc-") as temp_dir:
        report = Path(temp_dir) / "erc.json"
        return _run_cli(
            [
                "sch",
                "erc",
                "--severity-all",
                "--exit-code-violations",
                "--format",
                "json",
                "--output",
                str(report),
                str(schematic),
            ]
        )


@mcp.tool()
def run_drc(project_name: str) -> dict[str, object]:
    """Run KiCad DRC, including schematic parity and connectivity checks."""
    _, _, board = _project_files(project_name)
    if not board.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board}")
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-drc-") as temp_dir:
        report = Path(temp_dir) / "drc.json"
        return _run_cli(
            [
                "pcb",
                "drc",
                "--schematic-parity",
                "--severity-all",
                "--exit-code-violations",
                "--format",
                "json",
                "--output",
                str(report),
                str(board),
            ]
        )


@mcp.tool()
def export_manufacturing_files(
    project_name: str, output_directory: str = "fabrication"
) -> dict[str, object]:
    """Export Gerber and drill files only after KiCad 10 DRC passes."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", output_directory):
        raise ValueError(
            "output_directory must be a simple folder name inside the project."
        )
    _, _, board = _project_files(project_name)
    if not board.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board}")

    drc = run_drc(project_name)
    if not drc["success"]:
        raise RuntimeError(
            "Manufacturing export blocked because KiCad DRC did not pass. "
            f"DRC exit code: {drc['exit_code']}; {drc['stderr'] or drc['stdout']}"
        )

    output = project_path(project_name) / output_directory
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(
            f"Refusing to overwrite existing fabrication files: {output}"
        )
    output.mkdir(parents=True, exist_ok=True)
    gerbers = _run_cli(
        [
            "pcb",
            "export",
            "gerbers",
            "--output",
            str(output),
            "--layers",
            "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts",
            str(board),
        ],
        capture_report=False,
    )
    drills = _run_cli(
        [
            "pcb",
            "export",
            "drill",
            "--output",
            str(output),
            str(board),
        ],
        capture_report=False,
    )
    return {
        "success": bool(gerbers["success"] and drills["success"]),
        "output_directory": str(output),
        "drc": drc,
        "gerbers": gerbers,
        "drill_files": drills,
        "warning": "Review fabrication outputs and board requirements before ordering.",
    }


@mcp.tool()
def review_compliance(
    project_name: str,
    target_markets: list[str] | None = None,
    standards: list[str] | None = None,
) -> dict[str, object]:
    """Ask the AI client to collect missing standards context; provide advisory checks only."""
    _, schematic, board = _project_files(project_name)
    if not schematic.is_file() or not board.is_file():
        raise FileNotFoundError(
            "Create the project before requesting a compliance review."
        )
    result = compliance_questions(target_markets, standards)
    result["design_files"] = [str(schematic), str(board)]
    result["next_action"] = (
        "Ask the user the listed questions before making standards-specific design "
        "decisions. Do not claim certification."
        if result["status"] == "needs_user_input"
        else "Run ERC and DRC, review the named standards with qualified expertise, "
        "and obtain required testing/certification."
    )
    return result


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
