from __future__ import annotations

import csv
import contextlib
from html.parser import HTMLParser
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import kicad_sch_api as ksa
from mcp.server.fastmcp import FastMCP

from .calculations import (
    calculate_led_series_resistor as _calculate_led_series_resistor,
    calculate_ohms_law as _calculate_ohms_law,
    calculate_rc_lowpass as _calculate_rc_lowpass,
    calculate_voltage_divider as _calculate_voltage_divider,
)
from .core import compliance_questions, empty_board_text, project_path, workspace_root
from .ipc_bridge import get_ipc_client
from .layout_engine import (
    add_copper_zone_and_stitching as _add_copper_zone_and_stitching,
    calculate_controlled_impedance as _calculate_controlled_impedance,
    optimize_placement as _optimize_placement,
    run_local_autorouter as _run_local_autorouter,
)
from .library_engine import (
    extract_datasheet_part_spec as _extract_datasheet_part_spec,
    generate_ipc7351_footprint as _generate_ipc7351_footprint,
    generate_kicad_symbol as _generate_kicad_symbol,
)
from .bom_offline import lookup_offline_part as _lookup_offline_part
from .bom_online import lookup_live_bom_stock as _lookup_live_bom_stock
from .evidence_package import (
    export_design_evidence_package as _export_design_evidence_package,
)
from .session_store import (
    create_checkpoint as _create_checkpoint,
    get_session_diff as _get_session_diff,
    rollback_checkpoint as _rollback_checkpoint,
)
from .dpo_pipeline import (
    generate_contrastive_dpo_dataset as _generate_contrastive_dpo_dataset,
)
from .fab_profiles import (
    apply_fab_profile as _apply_fab_profile,
    list_fab_profiles as _list_fab_profiles,
)
from .verification_engine import (
    audit_power_and_thermal as _audit_power_and_thermal,
    create_hierarchical_sheet as _create_hierarchical_sheet,
    export_spice_netlist as _export_spice_netlist,
    inspect_visual_layout as _inspect_visual_layout,
    run_spice_sim as _run_spice_sim,
)


mcp = FastMCP(
    "kicad-mcp",
    instructions=(
        "You are a KiCad design assistant. Stay focused on KiCad and electronics "
        "design tasks, running offline by default for all schematic/PCB "
        "generation, ERC/DRC checks, and local inference (external datasheet or "
        "BOM availability lookups must remain separate and opt-in). Use "
        "search_kicad_docs for claims about installed KiCad documentation, "
        "search_symbols for installed symbols, and search_footprints for "
        "installed footprints. Use the deterministic circuit calculation tools "
        "for Ohm's law, divider, LED-resistor, and first-order RC calculations; "
        "state their assumptions and verify selected parts against datasheets. "
        "After placing footprints, use auto_size_board_outline only for an "
        "initial rectangular footprint-bounds fit; keep copper-layer selection "
        "explicit and verify mechanical and manufacturer constraints. "
        "Think and ask before designing: before calling "
        "create_project or adding components, review a complete subsystem "
        "checklist and ask the user to confirm missing choices so nothing "
        "essential is forgotten: (1) power source (battery cells/voltage, "
        "BMS/charger, USB-C/DC-in) and a physical power button/switch, (2) core "
        "MCU/radio and programming/coding interface (USB-C UART, BOOT/RESET), "
        "(3) main functional stage (mono vs. stereo channels, wattage, Hi-Fi I2S "
        "DAC vs. internal DAC, speaker/load specs), (4) user controls and I/O "
        "(play/pair, vol+/vol-, mode buttons, 3.5mm AUX-in, status/RGB LEDs), "
        "(5) protection and stability (fuses, ORing/reverse-polarity diodes, USB "
        "ESD, amp Zobel networks), and (6) mechanical/manufacturing/regulatory "
        "needs (enclosure size, M3 mounting holes, copper layers, board-shop DRC "
        "limits, target markets/standards). If market or standards context is "
        "missing, call review_compliance and ask its questions before "
        "standards-sensitive decisions. Use "
        "search_project_documents for supplied component datasheets and design "
        "requirements; distinguish sourced limits from assumptions and ask the "
        "user when a document is missing. Board dimensions depend on the "
        "enclosure and mechanical requirements, not a universal regulatory size "
        "standard. Select single-sided or an even copper stack from 2 to 32 "
        "layers. Always draw schematic wires using standardized 90-degree "
        "orthogonal (horizontal/vertical Manhattan) segments with KiCad's "
        "standard schematic wire width (stroke_width=0, never diagonal or "
        "45-degree wires). Never overlap components, wires, Reference/Value "
        "text, net labels, or power symbols; keep all symbols and wires cleanly "
        "inside the schematic page boundary, choosing A3/larger paper or extra "
        "sheets when needed. Orient schematic symbols with rotation so pins "
        "face signal/current flow and wires never cross through symbol bodies; "
        "keep passive Reference/Value text horizontal and outside symbol "
        "bodies, extend left-facing pin net labels leftward (rotation=180 on a "
        "wire stub), and share one power/GND symbol across stacked or adjacent "
        "power/GND pins instead of stacking duplicates. Always use real KiCad "
        "global power symbols (power:GND, power:+3V3, power:+5V, power:+BATT, "
        "power:VBUS, power:VCC, power:PWR_FLAG) via attach_power_symbol with "
        "clean wire-stub offsets (offset_x_mm/offset_y_mm) instead of plain "
        "text net labels for power and ground rails, and reserve net labels for "
        "cross-block signal buses. "
        "Size SMD packages appropriately for voltage, DC-bias, and power ratings "
        "(0603 for low-power signals/3.3V-5V decoupling, 0805 for audio coupling "
        "and 50V snubbers, 1206 for 10uF-22uF bulk MLCCs and Zobel power "
        "resistors, SMB for 3A Schottky diodes, 1812 for 3A fuses). Apply "
        "premium hardware practices: dedicated "
        "I2S DAC for audio quality, Zobel stability networks on power amp "
        "outputs, USB-C 5.1k CC resistors with ESD protection, M3 mounting "
        "holes, and explicit BMS/charger safety for Li-ion batteries. Assign a "
        "real schematic footprint before placing its matching PCB footprint. "
        "Configure DRC design rules with set_board_constraints using sourced "
        "board-shop requirements, then run ERC/DRC after edits and explain "
        "reported issues. Proactively analyze electrical, thermal, "
        "schematic-clarity, PCB-DFM/DRC, EMI/RF, and battery/power safety "
        "failure modes with likelihood/severity (High/Medium/Low) while "
        "designing, fix schematic/placement/sizing issues automatically, and "
        "flag remaining manual routing, heatsinking, BMS/charger, and "
        "compliance requirements. Never claim regulatory or EMC certification "
        "from these checks. A placed, unrouted board is not ready for "
        "fabrication."
    ),
)
_TARGET_KICAD_MAJOR = 10
_DOC_EXTENSIONS = {".adoc", ".html", ".htm", ".md", ".rst", ".txt"}
_DOCS_INDEX: list[tuple[str, str]] | None = None


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._ignored_tags: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._ignored_tags.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._ignored_tags and tag == self._ignored_tags[-1]:
            self._ignored_tags.pop()

    def handle_data(self, data: str) -> None:
        if not self._ignored_tags:
            self.parts.append(data)


def _kicad_doc_directories() -> list[Path]:
    configured = os.environ.get("KICAD_DOC_ROOT")
    if configured:
        return [Path(configured).expanduser()]
    return [
        install_dir / "share" / "doc" / "kicad"
        for install_dir in _kicad_install_directories()
    ]


def _load_kicad_docs_index() -> list[tuple[str, str]]:
    global _DOCS_INDEX
    if _DOCS_INDEX is not None:
        return _DOCS_INDEX

    directories = [path for path in _kicad_doc_directories() if path.is_dir()]
    if not directories:
        raise FileNotFoundError(
            "KiCad documentation was not found. Set KICAD_DOC_ROOT to a directory "
            "containing local KiCad documentation."
        )

    documents: list[tuple[str, str]] = []
    for directory in directories:
        for path in directory.rglob("*"):
            if (
                not path.is_file()
                or path.suffix.lower() not in _DOC_EXTENSIONS
                or path.stat().st_size > 2_000_000
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix.lower() in {".html", ".htm"}:
                parser = _HTMLTextExtractor()
                parser.feed(text)
                text = " ".join(parser.parts)
            documents.append((str(path.resolve()), " ".join(text.split())))

    if not documents:
        raise FileNotFoundError(
            "No supported KiCad documentation files found in "
            f"{directories}."
        )
    _DOCS_INDEX = documents
    return documents


def _kicad_install_directories() -> list[Path]:
    configured = os.environ.get("KICAD_INSTALL_DIR")
    if configured:
        return [Path(configured).expanduser()]

    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return [
        program_files / "KiCad" / "10.0",
        program_files / "KiCad" / "10.1",
    ]


def _find_kicad_cli() -> str | None:
    configured = os.environ.get("KICAD_CLI")
    if configured:
        executable = Path(configured).expanduser()
        if not executable.is_file():
            raise FileNotFoundError(f"KICAD_CLI does not exist: {executable}")
        return str(executable.resolve())

    for install_dir in _kicad_install_directories():
        for name in ("kicad-cli.exe", "kicad-cli"):
            candidate = install_dir / "bin" / name
            if candidate.is_file():
                return str(candidate.resolve())
    return shutil.which("kicad-cli")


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
        for attempt in range(6):
            try:
                schematic_object.save(str(path))
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))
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
    executable = _find_kicad_cli()
    if not executable:
        raise RuntimeError(
            "kicad-cli was not found. Set KICAD_INSTALL_DIR to the KiCad 10 "
            "installation directory or add its bin directory to PATH."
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

    cli = _find_kicad_cli()
    if cli:
        cli_directory = Path(cli).resolve().parent
        for name in ("python.exe", "python"):
            candidate = cli_directory / name
            if candidate.is_file():
                return str(candidate)
    for install_dir in _kicad_install_directories():
        for name in ("python.exe", "python"):
            candidate = install_dir / "bin" / name
            if candidate.is_file():
                return str(candidate.resolve())
    if importlib.util.find_spec("pcbnew") is not None:
        return sys.executable
    return None


def _kicad_footprint_roots() -> list[Path]:
    configured = os.environ.get("KICAD_FOOTPRINT_ROOT")
    if configured:
        return [Path(configured).expanduser()]
    return [
        install_dir / "share" / "kicad" / "footprints"
        for install_dir in _kicad_install_directories()
    ]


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
    if not re.fullmatch(
        r"(?:#(?:FLG|PWR)[0-9]{1,5}|[A-Za-z]{1,5}[0-9]{1,5}[A-Za-z]?)",
        reference,
    ):
        raise ValueError(
            "Reference must look like R1, U2, J3, C10, #PWR01, or #FLG01."
        )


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
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


@mcp.tool()
def get_kicad_status() -> dict[str, object]:
    """Report available KiCad CLI, Python pcbnew API, and workspace configuration."""
    cli = _find_kicad_cli()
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
    directories.extend(
        install_dir / "share" / "kicad" / "symbols"
        for install_dir in _kicad_install_directories()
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
def calculate_ohms_law(
    voltage_v: float | None = None,
    current_a: float | None = None,
    resistance_ohm: float | None = None,
) -> dict[str, object]:
    """Derive the missing V, I, or R and DC power from exactly two known values."""
    return _calculate_ohms_law(voltage_v, current_a, resistance_ohm)


@mcp.tool()
def calculate_voltage_divider(
    source_voltage_v: float,
    upper_resistance_ohm: float,
    lower_resistance_ohm: float,
    load_resistance_ohm: float | None = None,
    resistor_tolerance_percent: float = 0,
    source_tolerance_percent: float = 0,
) -> dict[str, object]:
    """Calculate loaded divider output, resistor power, and tolerance bounds."""
    return _calculate_voltage_divider(
        source_voltage_v,
        upper_resistance_ohm,
        lower_resistance_ohm,
        load_resistance_ohm,
        resistor_tolerance_percent,
        source_tolerance_percent,
    )


@mcp.tool()
def calculate_led_series_resistor(
    supply_voltage_v: float,
    led_forward_voltage_v: float,
    target_current_a: float,
) -> dict[str, object]:
    """Estimate an LED series resistor, rounded up to an E24 value, and its power."""
    return _calculate_led_series_resistor(
        supply_voltage_v, led_forward_voltage_v, target_current_a
    )


@mcp.tool()
def calculate_rc_lowpass(
    resistance_ohm: float,
    capacitance_f: float,
    resistance_tolerance_percent: float = 0,
    capacitance_tolerance_percent: float = 0,
) -> dict[str, object]:
    """Calculate RC time constant, cutoff, and tolerance bounds."""
    return _calculate_rc_lowpass(
        resistance_ohm,
        capacitance_f,
        resistance_tolerance_percent,
        capacitance_tolerance_percent,
    )


@mcp.tool()
def search_kicad_docs(query: str, max_results: int = 8) -> dict[str, object]:
    """Search local KiCad documentation without sending queries online."""
    if not query.strip():
        raise ValueError("Search query must not be empty.")
    if not 1 <= max_results <= 30:
        raise ValueError("max_results must be between 1 and 30.")
    terms = list(dict.fromkeys(re.findall(r"[a-z0-9_+-]+", query.casefold())))
    if not terms:
        raise ValueError("Search query must contain letters or numbers.")

    matches: list[tuple[int, dict[str, object]]] = []
    for path, text in _load_kicad_docs_index():
        folded = text.casefold()
        found_terms = [term for term in terms if term in folded]
        if not found_terms:
            continue
        occurrences = sum(folded.count(term) for term in found_terms)
        score = len(found_terms) * 100 + occurrences
        position = min(folded.find(term) for term in found_terms)
        start = max(0, position - 120)
        end = min(len(text), position + 280)
        matches.append(
            (
                score,
                {
                    "document": path,
                    "matched_terms": found_terms,
                    "snippet": text[start:end],
                },
            )
        )

    matches.sort(key=lambda result: result[0], reverse=True)
    return {
        "query": query,
        "documents": [item for _, item in matches[:max_results]],
        "local_only": True,
    }


@mcp.tool()
def search_project_documents(
    project_name: str, query: str, max_results: int = 8
) -> dict[str, object]:
    """Search local datasheets and requirements stored inside a project folder."""
    if not query.strip():
        raise ValueError("Search query must not be empty.")
    if not 1 <= max_results <= 30:
        raise ValueError("max_results must be between 1 and 30.")
    terms = list(dict.fromkeys(re.findall(r"[a-z0-9_+-]+", query.casefold())))
    if not terms:
        raise ValueError("Search query must contain letters or numbers.")

    root = project_path(project_name)
    if not root.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {root}")
    supported = {".adoc", ".html", ".htm", ".md", ".pdf", ".rst", ".txt"}
    documents: list[tuple[str, str, int | None]] = []
    for path in root.rglob("*"):
        if (
            path.is_symlink()
            or not path.is_file()
            or path.suffix.lower() not in supported
        ):
            continue
        if path.stat().st_size > 50_000_000:
            raise ValueError(f"Project reference document exceeds 50 MB: {path}")
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                raise ValueError(f"Encrypted PDF is not searchable: {path}")
            page_texts = [
                page.extract_text() or ""
                for page in reader.pages
            ]
            if not any(text.strip() for text in page_texts):
                raise ValueError(
                    f"No text could be extracted from {path}; scanned PDFs need OCR."
                )
            documents.extend(
                (str(path.resolve()), " ".join(text.split()), page_number)
                for page_number, text in enumerate(page_texts, start=1)
                if text.strip()
            )
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix.lower() in {".html", ".htm"}:
                parser = _HTMLTextExtractor()
                parser.feed(text)
                text = " ".join(parser.parts)
            documents.append((str(path.resolve()), " ".join(text.split()), None))

    if not documents:
        raise FileNotFoundError(
            f"No searchable project documents found under {root}. Add component "
            "datasheets or requirements as PDF, HTML, Markdown, RST, AsciiDoc, "
            "or text files."
        )

    matches: list[tuple[int, dict[str, object]]] = []
    for path, text, page_number in documents:
        folded = text.casefold()
        found_terms = [term for term in terms if term in folded]
        if not found_terms:
            continue
        score = len(found_terms) * 100 + sum(
            folded.count(term) for term in found_terms
        )
        position = min(folded.find(term) for term in found_terms)
        start = max(0, position - 160)
        end = min(len(text), position + 360)
        result: dict[str, object] = {
            "document": path,
            "matched_terms": found_terms,
            "snippet": text[start:end],
        }
        if page_number is not None:
            result["page"] = page_number
        matches.append((score, result))

    matches.sort(key=lambda result: result[0], reverse=True)
    return {
        "project_name": project_name,
        "query": query,
        "documents": [item for _, item in matches[:max_results]],
        "local_only": True,
        "note": "Search results quote supplied project documents; verify cited "
        "revision and conditions before applying component limits.",
    }


@mcp.tool()
def create_project(
    project_name: str,
    width_mm: float = 50.0,
    height_mm: float = 35.0,
    overwrite: bool = False,
    copper_layers: int = 2,
    paper_size: str = "A4",
) -> dict[str, str]:
    """Create a starter project; copper_layers is 1 or an even value from 2 to 32."""
    valid_papers = {"A4", "A3", "A2", "A1", "USLetter", "USLegal"}
    if paper_size not in valid_papers:
        raise ValueError(f"paper_size must be one of {sorted(valid_papers)}.")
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
                sch.set_paper_size(paper_size)
            _save_schematic(sch, staged_schematic)
            _atomic_text_write(
                staged_board,
                empty_board_text(width_mm, height_mm, copper_layers),
            )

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
        "copper_layers": str(copper_layers),
        "note": "The board is an unrouted outline only. Assign footprints, connect "
        "nets, and pass DRC before fabrication. For a single-sided board, KiCad "
        "keeps its minimum two-layer stack; route copper on only one side.",
    }


@mcp.tool()
def set_board_constraints(
    project_name: str,
    min_clearance_mm: float,
    min_track_width_mm: float,
    min_via_diameter_mm: float,
    min_via_drill_mm: float,
    min_copper_edge_clearance_mm: float,
) -> dict[str, object]:
    """Set PCB DRC minima from a selected manufacturer's published capabilities."""
    constraints = {
        "min_clearance": min_clearance_mm,
        "min_track_width": min_track_width_mm,
        "min_via_diameter": min_via_diameter_mm,
        "min_through_hole_diameter": min_via_drill_mm,
        "min_copper_edge_clearance": min_copper_edge_clearance_mm,
    }
    for name, value in constraints.items():
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a finite positive value in millimeters.")
    if min_via_drill_mm >= min_via_diameter_mm:
        raise ValueError("min_via_drill_mm must be smaller than min_via_diameter_mm.")

    project_file, schematic, board = _project_files(project_name)
    if not project_file.is_file() or not schematic.is_file() or not board.is_file():
        raise FileNotFoundError(
            "Create the complete KiCad project before setting its board constraints."
        )
    try:
        settings = json.loads(project_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Project settings are not valid JSON: {project_file}") from error
    if not isinstance(settings, dict):
        raise ValueError(f"Project settings must contain a JSON object: {project_file}")

    board_settings = settings.setdefault("board", {})
    if not isinstance(board_settings, dict):
        raise ValueError("Project board settings must be a JSON object.")
    design_settings = board_settings.setdefault("design_settings", {})
    if not isinstance(design_settings, dict):
        raise ValueError("Project board design_settings must be a JSON object.")
    rules = design_settings.setdefault("rules", {})
    if not isinstance(rules, dict):
        raise ValueError("Project board design_settings.rules must be a JSON object.")
    rules.update(constraints)

    net_settings = settings.setdefault("net_settings", {})
    if not isinstance(net_settings, dict):
        raise ValueError("Project net_settings must be a JSON object.")
    classes = net_settings.setdefault("classes", [])
    if not isinstance(classes, list):
        raise ValueError("Project net_settings.classes must be a JSON array.")
    default_class = next(
        (
            net_class
            for net_class in classes
            if isinstance(net_class, dict) and net_class.get("name") == "Default"
        ),
        None,
    )
    if default_class is None:
        default_class = {"name": "Default"}
        classes.append(default_class)
    default_class["clearance"] = min_clearance_mm
    default_class["track_width"] = min_track_width_mm
    default_class["via_diameter"] = min_via_diameter_mm
    default_class["via_drill"] = min_via_drill_mm

    _atomic_text_write(project_file, json.dumps(settings, indent=2) + "\n")
    return {
        "project_file": str(project_file),
        "configured_minima_mm": constraints,
        "note": "Values were taken from the supplied inputs, not inferred as "
        "universal standards. Verify them against the chosen fabricator and rerun DRC.",
    }


_VERTICAL_PASSIVES = frozenset(
    {"Device:R", "Device:C", "Device:C_Polarized", "Device:L", "Device:Fuse"}
)
_HORIZONTAL_PASSIVES = frozenset({"Device:D_Schottky", "Device:LED"})


def _position_passive_text(
    path: Path,
    reference: str,
    lib_id: str,
    cx: float,
    cy: float,
    rotation: float,
) -> None:
    rot_mod = int(round(rotation)) % 360
    prop_angle = 90 if rot_mod in (90, 270) else 0
    if lib_id == "Connector:Screw_Terminal_01x02":
        ref_xy = (round(cx, 3), round(cy - 3.81, 3))
        val_xy = (round(cx, 3), round(cy + 5.08, 3))
        prop_angle = 0
    elif lib_id in _VERTICAL_PASSIVES or lib_id in _HORIZONTAL_PASSIVES:
        is_horizontal = (
            (rot_mod in (90, 270))
            if lib_id in _VERTICAL_PASSIVES
            else (rot_mod in (0, 180))
        )
        if is_horizontal:
            x_anchor = cx + 1.27 if rot_mod == 90 else cx - 1.27
            ref_xy = (round(x_anchor, 3), round(cy - 3.81, 3))
            val_xy = (round(x_anchor, 3), round(cy + 3.81, 3))
        else:
            ref_xy = (round(cx + 3.0, 3), round(cy - 1.27, 3))
            val_xy = (round(cx + 3.0, 3), round(cy + 1.27, 3))
    else:
        return

    content = path.read_text(encoding="utf-8")
    marker = f'(property "Reference" "{reference}"'
    idx = content.find(marker)
    if idx < 0:
        return
    tail = content[idx:]
    updated = re.sub(
        r'(\(property "Reference" "'
        + re.escape(reference)
        + r'"\s*\(at\s+)[^\)]+(\))',
        rf"\g<1>{ref_xy[0]} {ref_xy[1]} {prop_angle}\g<2>",
        tail,
        count=1,
    )
    updated = re.sub(
        r'(\(property "Value" "[^"]*"\s*\(at\s+)[^\)]+(\))',
        rf"\g<1>{val_xy[0]} {val_xy[1]} {prop_angle}\g<2>",
        updated,
        count=1,
    )
    _atomic_text_write(path, content[:idx] + updated)


@mcp.tool()
def add_component(
    project_name: str,
    lib_id: str,
    reference: str,
    value: str,
    x_mm: float,
    y_mm: float,
    footprint: str = "",
    rotation: float = 0.0,
) -> dict[str, str]:
    """Add a KiCad library symbol to the schematic at the given millimeter position."""
    _validate_reference(reference)
    _validate_coordinates(x_mm, y_mm, rotation)
    if not lib_id or ":" not in lib_id:
        raise ValueError("lib_id must use KiCad's 'Library:Symbol' format.")
    if not value.strip():
        raise ValueError("Component value must not be empty.")
    schematic = _load_schematic(project_name)
    if any(item.reference == reference for item in schematic.components):
        raise ValueError(f"Reference {reference} already exists in this schematic.")
    snapped_x = round(round(x_mm / 2.54) * 2.54, 4)
    snapped_y = round(round(y_mm / 2.54) * 2.54, 4)
    component = schematic.components.add(
        lib_id=lib_id,
        reference=reference,
        value=value,
        position=(snapped_x, snapped_y),
        footprint=footprint,
        rotation=rotation,
    )
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    _position_passive_text(
        path,
        reference,
        lib_id,
        component.position.x,
        component.position.y,
        rotation,
    )
    return {
        "reference": component.reference,
        "lib_id": lib_id,
        "value": component.value,
        "footprint": footprint,
        "rotation": str(rotation),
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
    """Connect two symbol pins with standardized 90-degree orthogonal schematic wires."""
    schematic = _load_schematic(project_name)
    pos_a = schematic.get_component_pin_position(reference_a, pin_a)
    if pos_a is None:
        raise ValueError(f"Pin {reference_a}.{pin_a} was not found.")
    pos_b = schematic.get_component_pin_position(reference_b, pin_b)
    if pos_b is None:
        raise ValueError(f"Pin {reference_b}.{pin_b} was not found.")

    existing_segments: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for wire in schematic.wires:
        pts = list(wire.points)
        for p1, p2 in zip(pts, pts[1:]):
            seg = tuple(
                sorted(
                    [
                        (round(float(p1.x) * 100), round(float(p1.y) * 100)),
                        (round(float(p2.x) * 100), round(float(p2.y) * 100)),
                    ]
                )
            )
            existing_segments.add(seg)  # type: ignore[arg-type]

    def _add_unique_wire(p1: tuple[float, float], p2: tuple[float, float]) -> None:
        if abs(p1[0] - p2[0]) < 1e-4 and abs(p1[1] - p2[1]) < 1e-4:
            return
        seg = tuple(
            sorted(
                [
                    (round(float(p1[0]) * 100), round(float(p1[1]) * 100)),
                    (round(float(p2[0]) * 100), round(float(p2[1]) * 100)),
                ]
            )
        )
        if seg in existing_segments:
            return
        existing_segments.add(seg)  # type: ignore[arg-type]
        schematic.wires.add(start=p1, end=p2, stroke_width=0.0)

    if abs(pos_a.x - pos_b.x) < 1e-4 or abs(pos_a.y - pos_b.y) < 1e-4:
        _add_unique_wire((pos_a.x, pos_a.y), (pos_b.x, pos_b.y))
    else:
        mid_x = round(round(((pos_a.x + pos_b.x) / 2.0) / 2.54) * 2.54, 4)
        if abs(mid_x - pos_a.x) < 1e-4 or abs(mid_x - pos_b.x) < 1e-4:
            _add_unique_wire((pos_a.x, pos_a.y), (pos_b.x, pos_a.y))
            _add_unique_wire((pos_b.x, pos_a.y), (pos_b.x, pos_b.y))
        else:
            _add_unique_wire((pos_a.x, pos_a.y), (mid_x, pos_a.y))
            _add_unique_wire((mid_x, pos_a.y), (mid_x, pos_b.y))
            _add_unique_wire((mid_x, pos_b.y), (pos_b.x, pos_b.y))

    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "connected": f"{reference_a}.{pin_a} -> {reference_b}.{pin_b}",
        "routing": "orthogonal_90deg",
        "schematic_file": str(path),
    }


@mcp.tool()
def attach_power_symbol(
    project_name: str,
    reference: str,
    pin_number: str,
    power_symbol: str,
    offset_x_mm: float = 0.0,
    offset_y_mm: float = 0.0,
) -> dict[str, str]:
    """Place a KiCad power symbol (e.g. power:GND, power:+3V3) on a pin or stub, reusing an existing symbol if already connected."""
    _validate_coordinates(offset_x_mm, offset_y_mm)
    if not power_symbol.startswith("power:") or len(power_symbol) <= len("power:"):
        raise ValueError(
            "power_symbol must use KiCad's 'power:<Symbol>' format (e.g. power:GND)."
        )
    schematic = _load_schematic(project_name)
    position = schematic.get_component_pin_position(reference, pin_number)
    if position is None:
        raise ValueError(f"Pin {reference}.{pin_number} was not found.")

    _, path, _ = _project_files(project_name)

    def _pt_key(px: float, py: float) -> tuple[int, int]:
        return (round(float(px) * 100), round(float(py) * 100))

    adjacency: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for wire in schematic.wires:
        pts = list(wire.points)
        for p1, p2 in zip(pts, pts[1:]):
            k1 = _pt_key(p1.x, p1.y)
            k2 = _pt_key(p2.x, p2.y)
            adjacency.setdefault(k1, []).append(k2)
            adjacency.setdefault(k2, []).append(k1)

    start_key = _pt_key(position.x, position.y)
    reachable = {start_key}
    queue = [start_key]
    while queue:
        curr = queue.pop()
        for nxt in adjacency.get(curr, ()):
            if nxt not in reachable:
                reachable.add(nxt)
                queue.append(nxt)

    for existing in schematic.components:
        if existing.lib_id == power_symbol and _pt_key(existing.position.x, existing.position.y) in reachable:
            return {
                "pin": f"{reference}.{pin_number}",
                "power_symbol": power_symbol,
                "reference": str(existing.reference),
                "reused_existing": "true",
                "schematic_file": str(path),
            }

    target_x = position.x + offset_x_mm
    target_y = position.y + offset_y_mm
    if abs(offset_x_mm) >= 1e-4 or abs(offset_y_mm) >= 1e-4:
        if abs(offset_x_mm) < 1e-4 or abs(offset_y_mm) < 1e-4:
            schematic.wires.add(
                start=(position.x, position.y),
                end=(target_x, target_y),
                stroke_width=0.0,
            )
        else:
            schematic.wires.add(
                start=(position.x, position.y),
                end=(target_x, position.y),
                stroke_width=0.0,
            )
            schematic.wires.add(
                start=(target_x, position.y),
                end=(target_x, target_y),
                stroke_width=0.0,
            )

    symbol_name = power_symbol.split(":", 1)[1]
    prefix = "#FLG" if symbol_name == "PWR_FLAG" else "#PWR"
    existing_refs = {str(item.reference) for item in schematic.components}
    power_ref = next(
        f"{prefix}{index:02d}"
        for index in range(1, 10000)
        if f"{prefix}{index:02d}" not in existing_refs
    )
    schematic.components.add(
        lib_id=power_symbol,
        reference=power_ref,
        value=symbol_name,
        position=(target_x, target_y),
        footprint="",
    )
    _, path, _ = _project_files(project_name)
    _save_schematic(schematic, path)
    return {
        "pin": f"{reference}.{pin_number}",
        "power_symbol": power_symbol,
        "reference": power_ref,
        "reused_existing": "false",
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
    project_name: str,
    reference: str,
    pin_number: str,
    label: str,
    offset_x_mm: float = 0.0,
    offset_y_mm: float = 0.0,
    rotation: float | None = None,
) -> dict[str, str]:
    """Place a schematic net label on a pin with automatic outward wire stub so text never overlaps symbols."""
    _validate_coordinates(offset_x_mm, offset_y_mm)
    if not label.strip():
        raise ValueError("Label must not be empty.")
    schematic = _load_schematic(project_name)
    position = schematic.get_component_pin_position(reference, pin_number)
    if position is None:
        raise ValueError(f"Pin {reference}.{pin_number} was not found.")

    comp = next((c for c in schematic.components if c.reference == reference), None)
    if (
        abs(offset_x_mm) < 1e-4
        and abs(offset_y_mm) < 1e-4
        and rotation is None
        and comp is not None
    ):
        if position.x < comp.position.x - 0.5:
            dx, dy, rot = -2.54, 0.0, 180.0
        elif position.x > comp.position.x + 0.5:
            dx, dy, rot = 2.54, 0.0, 0.0
        else:
            dx, dy, rot = 0.0, 0.0, 0.0
    else:
        dx = offset_x_mm
        dy = offset_y_mm
        rot = 0.0 if rotation is None else float(rotation)

    target_x = position.x + dx
    target_y = position.y + dy
    if abs(dx) >= 1e-4 or abs(dy) >= 1e-4:
        if abs(dx) < 1e-4 or abs(dy) < 1e-4:
            schematic.wires.add(
                start=(position.x, position.y),
                end=(target_x, target_y),
                stroke_width=0.0,
            )
        else:
            schematic.wires.add(
                start=(position.x, position.y),
                end=(target_x, position.y),
                stroke_width=0.0,
            )
            schematic.wires.add(
                start=(target_x, position.y),
                end=(target_x, target_y),
                stroke_width=0.0,
            )

    schematic.add_label(label, position=(target_x, target_y), rotation=rot)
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
        if str(component.reference).startswith("#"):
            continue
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
def search_footprints(query: str, max_results: int = 30) -> dict[str, object]:
    """Search installed KiCad footprint libraries for usable footprint IDs."""
    if not query.strip():
        raise ValueError("Search query must not be empty.")
    if not 1 <= max_results <= 100:
        raise ValueError("max_results must be between 1 and 100.")
    roots = [root.resolve() for root in _kicad_footprint_roots() if root.is_dir()]
    libraries = sorted(
        (library for root in roots for library in root.glob("*.pretty")),
        key=lambda library: str(library).casefold(),
    )
    if not libraries:
        raise FileNotFoundError(
            "No KiCad footprint libraries were found. Set KICAD_FOOTPRINT_ROOT "
            "to the directory containing *.pretty libraries."
        )

    needle = query.casefold()
    matches: list[str] = []
    for library in libraries:
        library_name = library.name.removesuffix(".pretty")
        for footprint in sorted(library.glob("*.kicad_mod")):
            footprint_id = f"{library_name}:{footprint.stem}"
            if needle in footprint_id.casefold():
                matches.append(footprint_id)
                if len(matches) >= max_results:
                    return {
                        "query": query,
                        "footprints": matches,
                        "truncated": True,
                    }
    return {"query": query, "footprints": matches, "truncated": False}


@mcp.tool()
def auto_size_board_outline(
    project_name: str, margin_mm: float = 2.0
) -> dict[str, object]:
    """Fit the starter rectangle around placed footprints with a chosen margin."""
    if not math.isfinite(margin_mm) or not 0 < margin_mm <= 50:
        raise ValueError("margin_mm must be greater than 0 and no more than 50 mm.")
    _, _, board = _project_files(project_name)
    if not board.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board}")
    return _run_pcbnew(
        {
            "operation": "auto_size_board_outline",
            "board_path": str(board),
            "margin_mm": margin_mm,
        }
    )


@mcp.tool()
def place_footprint(
    project_name: str,
    footprint_id: str,
    reference: str,
    x_mm: float,
    y_mm: float,
    rotation_degrees: float = 0,
) -> dict[str, str]:
    """Place a schematic-matched footprint at any angle, including 45 degrees."""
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
    root = next(
        (path.resolve() for path in _kicad_footprint_roots() if path.is_dir()),
        None,
    )
    if root is None:
        raise RuntimeError(
            "KiCad footprint libraries were not found. Set KICAD_FOOTPRINT_ROOT "
            "to the directory containing *.pretty libraries."
        )
    library, name = footprint_id.split(":", 1)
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


_PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
    "USLetter": (279.4, 215.9),
    "USLegal": (355.6, 215.9),
    "USLedger": (431.8, 279.4),
}

_POWER_RAIL_LABEL_NAMES = frozenset(
    {
        "GND",
        "AGND",
        "DGND",
        "PGND",
        "VCC",
        "VDD",
        "VBUS",
        "+3V3",
        "+5V",
        "+12V",
        "+BATT",
        "3V3",
        "5V",
    }
)


@mcp.tool()
def check_schematic_rules(project_name: str) -> dict[str, object]:
    """Run automated ERC-style schematic quality rules (90-deg wires, default width, overlaps, power symbols, page bounds)."""
    _, schematic_path, _ = _project_files(project_name)
    if not schematic_path.is_file():
        raise FileNotFoundError(f"Schematic does not exist: {schematic_path}")

    schematic = _load_schematic(project_name)
    raw = schematic_path.read_text(encoding="utf-8", errors="replace")
    paper_match = re.search(r'\(paper\s+"?([^"\s\)]+)"?\)', raw)
    paper = paper_match.group(1) if paper_match else "A4"
    page_w, page_h = _PAPER_SIZES_MM.get(paper, (420.0, 297.0))
    margin = 8.0

    violations: list[dict[str, str]] = []

    seen_wires: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for wire in schematic.wires:
        pts = list(wire.points)
        for p1, p2 in zip(pts, pts[1:]):
            seg_key = tuple(
                sorted(
                    [
                        (round(float(p1.x) * 100), round(float(p1.y) * 100)),
                        (round(float(p2.x) * 100), round(float(p2.y) * 100)),
                    ]
                )
            )
            if seg_key in seen_wires:
                violations.append(
                    {
                        "rule": "duplicate_wire",
                        "severity": "warning",
                        "detail": (
                            f"Duplicate overlapping wire ({p1.x:.2f},{p1.y:.2f}) -> "
                            f"({p2.x:.2f},{p2.y:.2f})."
                        ),
                    }
                )
            else:
                seen_wires.add(seg_key)  # type: ignore[arg-type]
            if abs(p1.x - p2.x) > 0.01 and abs(p1.y - p2.y) > 0.01:
                violations.append(
                    {
                        "rule": "diagonal_wire",
                        "severity": "error",
                        "detail": (
                            f"Non-orthogonal wire ({p1.x:.2f},{p1.y:.2f}) -> "
                            f"({p2.x:.2f},{p2.y:.2f}); use 90-degree Manhattan segments."
                        ),
                    }
                )
            for px, py in ((p1.x, p1.y), (p2.x, p2.y)):
                if not (margin <= px <= page_w - margin and margin <= py <= page_h - margin):
                    violations.append(
                        {
                            "rule": "out_of_page_bounds",
                            "severity": "error",
                            "detail": f"Wire endpoint ({px:.2f},{py:.2f}) is outside {paper} sheet bounds.",
                        }
                    )

    for width, stype in re.findall(
        r"\(wire[\s\S]*?\(stroke\s*\(width\s+([^\)]+)\)\s*\(type\s+([^\)]+)\)", raw
    ):
        if width.strip() != "0" or stype.strip() != "default":
            violations.append(
                {
                    "rule": "non_default_wire_width",
                    "severity": "warning",
                    "detail": (
                        f"Wire stroke (width {width.strip()}, type {stype.strip()}) "
                        "does not match KiCad standard (width 0, type default)."
                    ),
                }
            )

    power_syms = [c for c in schematic.components if str(c.reference).startswith("#")]
    phys_syms = [c for c in schematic.components if not str(c.reference).startswith("#")]

    for c in schematic.components:
        cx, cy = float(c.position.x), float(c.position.y)
        if not (margin <= cx <= page_w - margin and margin <= cy <= page_h - margin):
            violations.append(
                {
                    "rule": "out_of_page_bounds",
                    "severity": "error",
                    "detail": f"Symbol {c.reference} at ({cx:.2f},{cy:.2f}) is outside {paper} sheet bounds.",
                }
            )

    for idx, a in enumerate(power_syms):
        for b in power_syms[idx + 1 :]:
            dist = math.hypot(a.position.x - b.position.x, a.position.y - b.position.y)
            if dist < 4.5:
                violations.append(
                    {
                        "rule": "overlapping_power_symbols",
                        "severity": "error",
                        "detail": (
                            f"Power symbols {a.reference} ({a.value}) and "
                            f"{b.reference} ({b.value}) are only {dist:.2f} mm apart "
                            "(share one symbol on stacked/adjacent pins)."
                        ),
                    }
                )

    for idx, a in enumerate(phys_syms):
        for b in phys_syms[idx + 1 :]:
            dist = math.hypot(a.position.x - b.position.x, a.position.y - b.position.y)
            if dist < 5.0:
                violations.append(
                    {
                        "rule": "overlapping_components",
                        "severity": "error",
                        "detail": (
                            f"Components {a.reference} and {b.reference} are only "
                            f"{dist:.2f} mm apart."
                        ),
                    }
                )

    for label_text in re.findall(r'\(label\s+"([^"]+)"', raw):
        if label_text.strip().upper() in _POWER_RAIL_LABEL_NAMES:
            violations.append(
                {
                    "rule": "plain_text_power_label",
                    "severity": "error",
                    "detail": (
                        f"Plain text label '{label_text}' used for a power/ground rail; "
                        "use attach_power_symbol with a real KiCad power:* symbol instead."
                    ),
                }
            )

    return {
        "passed": len(violations) == 0,
        "paper": paper,
        "violation_count": len(violations),
        "violations": violations,
        "schematic_file": str(schematic_path),
    }


@mcp.tool()
def auto_fix_schematic(project_name: str) -> dict[str, object]:
    """Automatically fix schematic clarity violations (duplicate wires, diagonal wires, wire widths, duplicate close power symbols) and re-run ERC."""
    _, schematic_path, _ = _project_files(project_name)
    if not schematic_path.is_file():
        raise FileNotFoundError(f"Schematic does not exist: {schematic_path}")

    schematic = _load_schematic(project_name)
    fixes = {
        "duplicate_wires_removed": 0,
        "diagonal_wires_orthogonalized": 0,
        "wire_widths_normalized": 0,
        "duplicate_power_symbols_removed": 0,
    }

    seen_wires: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    to_remove_wire_uuids: list[str] = []
    orthogonal_additions: list[tuple[tuple[float, float], tuple[float, float]]] = []

    for wire in list(schematic.wires):
        pts = list(wire.points)
        if len(pts) < 2:
            continue
        p1, p2 = pts[0], pts[-1]
        seg_key = tuple(
            sorted(
                [
                    (round(float(p1.x) * 100), round(float(p1.y) * 100)),
                    (round(float(p2.x) * 100), round(float(p2.y) * 100)),
                ]
            )
        )
        if seg_key in seen_wires:
            to_remove_wire_uuids.append(wire.uuid)
            fixes["duplicate_wires_removed"] += 1
            continue
        seen_wires.add(seg_key)  # type: ignore[arg-type]

        if abs(p1.x - p2.x) > 0.01 and abs(p1.y - p2.y) > 0.01:
            to_remove_wire_uuids.append(wire.uuid)
            orthogonal_additions.append(((float(p1.x), float(p1.y)), (float(p2.x), float(p1.y))))
            orthogonal_additions.append(((float(p2.x), float(p1.y)), (float(p2.x), float(p2.y))))
            fixes["diagonal_wires_orthogonalized"] += 1

    for uid in to_remove_wire_uuids:
        schematic.wires.remove(uid)
    for start, end in orthogonal_additions:
        schematic.wires.add(start=start, end=end, stroke_width=0.0)

    # Remove duplicate identical power symbols closer than 4.5 mm
    power_syms = [c for c in schematic.components if str(c.reference).startswith("#PWR")]
    removed_refs: set[str] = set()
    for idx, a in enumerate(power_syms):
        if a.reference in removed_refs:
            continue
        for b in power_syms[idx + 1 :]:
            if b.reference in removed_refs:
                continue
            if a.lib_id == b.lib_id and math.hypot(a.position.x - b.position.x, a.position.y - b.position.y) < 4.5:
                schematic.components.remove(b.reference)
                removed_refs.add(b.reference)
                fixes["duplicate_power_symbols_removed"] += 1

    if any(fixes.values()):
        _save_schematic(schematic, schematic_path)

    raw = schematic_path.read_text(encoding="utf-8")
    normalized_raw, norm_count = re.subn(
        r"(\(wire[\s\S]*?\(stroke\s*)\(width\s+(?!0\))[^\)]+\)\s*\(type\s+[^\)]+\)",
        r"\1(width 0) (type default)",
        raw,
    )
    if norm_count:
        _atomic_text_write(schematic_path, normalized_raw)
        fixes["wire_widths_normalized"] = norm_count

    erc_after = run_erc(project_name)
    return {
        "fixes_applied": fixes,
        "erc_success": erc_after["success"],
        "schematic_rule_checks": erc_after["schematic_rule_checks"],
        "schematic_file": str(schematic_path),
    }


@mcp.tool()
def run_erc(project_name: str) -> dict[str, object]:
    """Run KiCad's native schematic Electrical Rules Checker (ERC) plus automated schematic quality rules."""
    _, schematic, _ = _project_files(project_name)
    if not schematic.is_file():
        raise FileNotFoundError(f"Schematic does not exist: {schematic}")
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-erc-") as temp_dir:
        report = Path(temp_dir) / "erc.json"
        result = _run_cli(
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
    result["schematic_rule_checks"] = check_schematic_rules(project_name)
    return result


@mcp.tool()
def run_drc(project_name: str) -> dict[str, object]:
    """Run DRC using configured project constraints, plus parity/connectivity checks."""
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


@mcp.tool()
def get_kicad_ipc_status() -> dict[str, object]:
    """Report KiCad 10 official IPC API (kipy) status and active dual-mode backend."""
    return get_ipc_client().get_status()


@mcp.tool()
def get_live_selection() -> dict[str, object]:
    """Read currently selected footprints, nets, tracks, vias, and zones from the open KiCad 10 PCB Editor."""
    return get_ipc_client().get_live_selection()


@mcp.tool()
def get_live_board_summary() -> dict[str, object]:
    """Inspect the live open KiCad 10 PCB (copper layers, stackup, item/net counts, and selection) over IPC."""
    return get_ipc_client().get_live_board_summary()


@mcp.tool()
def refill_live_zones(block: bool = True) -> dict[str, object]:
    """Refill copper zones in the currently open KiCad 10 PCB Editor over IPC."""
    return get_ipc_client().refill_live_zones(block=block)


@mcp.tool()
def move_footprint_live(
    reference: str,
    x_mm: float,
    y_mm: float,
    rotation_degrees: float | None = None,
) -> dict[str, object]:
    """Move or rotate a footprint in-memory in KiCad 10 PCB Editor inside a single Undo commit."""
    return get_ipc_client().move_footprint_live(
        reference=reference,
        x_mm=x_mm,
        y_mm=y_mm,
        rotation_degrees=rotation_degrees,
    )


@mcp.tool()
def calculate_controlled_impedance(
    target_ohm: float = 50.0,
    dielectric_height_mm: float = 0.21,
    er: float = 4.6,
    copper_thickness_mm: float = 0.035,
    mode: str = "microstrip",
    diff_gap_mm: float = 0.15,
    project_name: str | None = None,
    netclass_name: str | None = None,
) -> dict[str, object]:
    """Solve 50-Ohm microstrip or 90/100-Ohm differential trace width and optionally write a KiCad Net Class."""
    return _calculate_controlled_impedance(
        target_ohm=target_ohm,
        dielectric_height_mm=dielectric_height_mm,
        er=er,
        copper_thickness_mm=copper_thickness_mm,
        mode=mode,
        diff_gap_mm=diff_gap_mm,
        project_name=project_name,
        netclass_name=netclass_name,
    )


@mcp.tool()
def optimize_placement(
    project_name: str,
    locked_refs: list[str] | None = None,
    margin_mm: float = 4.0,
    min_spacing_mm: float = 3.5,
    iterations: int = 250,
    apply_changes: bool = False,
) -> dict[str, object]:
    """Run functional & EMI-aware HPWL simulated-annealing PCB placement optimization (dry-run by default)."""
    return _optimize_placement(
        project_name=project_name,
        locked_refs=locked_refs,
        margin_mm=margin_mm,
        min_spacing_mm=min_spacing_mm,
        iterations=iterations,
        apply_changes=apply_changes,
    )


@mcp.tool()
def add_copper_zone_and_stitching(
    project_name: str,
    net_name: str = "GND",
    layers: list[str] | None = None,
    clearance_mm: float = 0.25,
    edge_inset_mm: float = 0.5,
    add_via_stitching: bool = True,
    max_freq_ghz: float = 2.4,
    via_pitch_mm: float | None = None,
    keepout_box_mm: list[float] | None = None,
) -> dict[str, object]:
    """Add deterministic GND/power copper pour zones, optional RF keepout box, and lambda/20 via stitching."""
    ko_tuple = (
        (float(keepout_box_mm[0]), float(keepout_box_mm[1]), float(keepout_box_mm[2]), float(keepout_box_mm[3]))
        if keepout_box_mm and len(keepout_box_mm) == 4
        else None
    )
    return _add_copper_zone_and_stitching(
        project_name=project_name,
        net_name=net_name,
        layers=layers,
        clearance_mm=clearance_mm,
        edge_inset_mm=edge_inset_mm,
        add_via_stitching=add_via_stitching,
        max_freq_ghz=max_freq_ghz,
        via_pitch_mm=via_pitch_mm,
        keepout_box_mm=ko_tuple,
    )


@mcp.tool()
def run_local_autorouter(
    project_name: str,
    engine: str = "auto",
    max_passes: int = 20,
) -> dict[str, object]:
    """Run a local offline PCB autorouter (Freerouting JAR or KiCadRoutingTools) with zero cloud calls."""
    return _run_local_autorouter(
        project_name=project_name,
        engine=engine,
        max_passes=max_passes,
    )


@mcp.tool()
def extract_datasheet_part_spec(pdf_path: str, max_pages: int = 40) -> dict[str, object]:
    """Scan a local PDF datasheet offline for pin table candidates and mechanical outline pages."""
    return _extract_datasheet_part_spec(pdf_path=pdf_path, max_pages=max_pages)


@mcp.tool()
def generate_custom_symbol(
    project_name: str,
    part_name: str,
    pins: list[dict[str, object]],
    reference_prefix: str = "U",
    footprint_id: str = "",
    datasheet: str = "",
    description: str = "",
    expected_pin_count: int | None = None,
    has_exposed_pad: bool = False,
) -> dict[str, object]:
    """Generate a KLC-validated 100-mil-grid KiCad 10 .kicad_sym symbol with deterministic ERC pin types."""
    return _generate_kicad_symbol(
        project_name=project_name,
        part_name=part_name,
        pins=pins,
        reference_prefix=reference_prefix,
        footprint_id=footprint_id,
        datasheet=datasheet,
        description=description,
        expected_pin_count=expected_pin_count,
        has_exposed_pad=has_exposed_pad,
    )


@mcp.tool()
def generate_ipc7351_footprint(
    project_name: str,
    part_name: str,
    package_family: str,
    pin_count: int,
    body_x_mm: float,
    body_y_mm: float,
    pitch_mm: float,
    lead_width_mm: float,
    lead_length_mm: float,
    view_orientation: str = "TOP_VIEW",
    body_height_mm: float = 1.0,
    ep_x_mm: float = 0.0,
    ep_y_mm: float = 0.0,
    density_level: str = "B",
    add_thermal_vias: bool = False,
    step_model_path: str = "",
) -> dict[str, object]:
    """Generate a top-view IPC-7351B .kicad_mod footprint (with 55-65% EP windowpane paste & KLC check)."""
    return _generate_ipc7351_footprint(
        project_name=project_name,
        spec_dict={
            "part_name": part_name,
            "package_family": package_family,
            "view_orientation": view_orientation,
            "pin_count": pin_count,
            "body_x_mm": body_x_mm,
            "body_y_mm": body_y_mm,
            "body_height_mm": body_height_mm,
            "pitch_mm": pitch_mm,
            "lead_width_mm": lead_width_mm,
            "lead_length_mm": lead_length_mm,
            "ep_x_mm": ep_x_mm,
            "ep_y_mm": ep_y_mm,
            "density_level": density_level,
            "add_thermal_vias": add_thermal_vias,
            "step_model_path": step_model_path,
        },
    )


@mcp.tool()
def export_spice_netlist(project_name: str) -> dict[str, object]:
    """Export the project schematic to a SPICE (.cir) netlist via kicad-cli."""
    return _export_spice_netlist(project_name=project_name)


@mcp.tool()
def run_spice_sim(
    netlist_text: str,
    analysis: str = "op",
) -> dict[str, object]:
    """Run an offline ngspice batch simulation (.op, .ac, or .tran) via KiCad 10's bundled ngspice."""
    return _run_spice_sim(netlist_text=netlist_text, analysis=analysis)


@mcp.tool()
def audit_power_and_thermal(
    project_name: str,
    net_current_map_a: dict[str, float],
    copper_oz: float = 1.0,
    max_temp_rise_c: float = 10.0,
) -> dict[str, object]:
    """Audit PCB power tracks and vias against IPC-2221 current capacity and DC voltage drop."""
    return _audit_power_and_thermal(
        project_name=project_name,
        net_current_map_a=net_current_map_a,
        copper_oz=copper_oz,
        max_temp_rise_c=max_temp_rise_c,
    )


@mcp.tool()
def create_hierarchical_sheet(
    project_name: str,
    sheet_name: str,
    filename: str,
    x_mm: float = 50.8,
    y_mm: float = 50.8,
    width_mm: float = 35.56,
    height_mm: float = 25.4,
    pins: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    """Create a KiCad 10 hierarchical sub-sheet with matching hierarchical labels and insert it into the root schematic."""
    return _create_hierarchical_sheet(
        project_name=project_name,
        sheet_name=sheet_name,
        filename=filename,
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=width_mm,
        height_mm=height_mm,
        pins=pins,
    )


@mcp.tool()
def inspect_visual_layout(
    project_name: str,
    target: str = "schematic",
    render_png: bool = False,
    use_vlm: bool = False,
    vlm_model: str = "qwen3.5:2b",
) -> dict[str, object]:
    """Export schematic/PCB SVG (+ optional PNG raster & local qwen3.5 VLM visual critique)."""
    return _inspect_visual_layout(
        project_name=project_name,
        target=target,
        render_png=render_png,
        use_vlm=use_vlm,
        vlm_model=vlm_model,
    )


@mcp.tool()
def list_fab_profiles() -> dict[str, object]:
    """List bundled declarative fabricator DFM rule-packs (JLCPCB, PCBWay, Eurocircuits)."""
    return _list_fab_profiles()


@mcp.tool()
def apply_fab_profile(project_name: str, profile_name: str) -> dict[str, object]:
    """Apply a versioned fabricator DFM rule-pack to .kicad_pro and generate custom .kicad_dru rules."""
    return _apply_fab_profile(project_name=project_name, profile_name=profile_name)


@mcp.tool()
def lookup_offline_part(
    query: str,
    db_path: str | None = None,
    basic_only: bool = False,
    max_results: int = 10,
) -> dict[str, object]:
    """Search a local offline SQLite parts catalog (JLCPCB/LCSC snapshot) with zero network calls."""
    return _lookup_offline_part(
        query=query,
        db_path=db_path,
        basic_only=basic_only,
        max_results=max_results,
    )


@mcp.tool()
def lookup_live_bom_stock(
    mpn: str,
    manufacturer: str = "",
    provider: str = "auto",
) -> dict[str, object]:
    """Opt-in live BOM stock/lifecycle lookup (Mouser/DigiKey/Octopart); blocked unless allow_online_apis is enabled."""
    return _lookup_live_bom_stock(
        mpn=mpn,
        manufacturer=manufacturer,
        provider=provider,
    )


@mcp.tool()
def generate_contrastive_dpo_dataset(
    output_path: str = "models/dpo_eda_pairs.jsonl",
) -> dict[str, object]:
    """Generate compiler-verified contrastive ERC/DRC DPO (prompt, chosen, rejected) JSONL pairs."""
    return _generate_contrastive_dpo_dataset(output_path=output_path)


@mcp.tool()
def create_checkpoint(project_name: str, label: str = "manual") -> dict[str, object]:
    """Snapshot tracked KiCad project files into the SQLite session journal with SHA-256 digests."""
    return _create_checkpoint(project_name=project_name, label=label)


@mcp.tool()
def rollback_checkpoint(
    project_name: str, checkpoint_id: str | None = None
) -> dict[str, object]:
    """Restore byte-identical pre-state KiCad project files from a SQLite session checkpoint."""
    return _rollback_checkpoint(project_name=project_name, checkpoint_id=checkpoint_id)


@mcp.tool()
def get_session_diff(
    project_name: str, checkpoint_id: str | None = None
) -> dict[str, object]:
    """Compare current KiCad project files against a stored session checkpoint."""
    return _get_session_diff(project_name=project_name, checkpoint_id=checkpoint_id)


@mcp.tool()
def export_design_evidence_package(project_name: str) -> dict[str, object]:
    """Export EVIDENCE_MANIFEST.json (SHA-256 digests + ERC/DRC status) and HUMAN_SIGNOFF_CHECKLIST.md."""
    erc_res = None
    drc_res = None
    try:
        erc_res = run_erc(project_name)
    except Exception:
        pass
    try:
        drc_res = run_drc(project_name)
    except Exception:
        pass
    return _export_design_evidence_package(
        project_name=project_name,
        erc_result=erc_res,
        drc_result=drc_res,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
