from __future__ import annotations

import base64
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from typing import Any

from .core import project_path

_COPPER_RESISTIVITY_20C = 1.724e-8  # Ohm*m
_COPPER_TEMPCO = 0.00393  # /degC
_MM_TO_MIL = 1000.0 / 25.4


def _find_kicad_cli_path() -> str | None:
    found = shutil.which("kicad-cli")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"),
        Path(r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _find_ngspice_dll() -> Path | None:
    cli = _find_kicad_cli_path()
    candidates: list[Path] = []
    if cli:
        candidates.append(Path(cli).resolve().parent / "ngspice.dll")
    candidates.append(Path(r"C:\Program Files\KiCad\10.0\bin\ngspice.dll"))
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def export_spice_netlist(project_name: str) -> dict[str, Any]:
    """Export a KiCad schematic to SPICE netlist format via kicad-cli."""
    proj_dir = project_path(project_name)
    sch_file = proj_dir / f"{proj_dir.name}.kicad_sch"
    if not sch_file.is_file():
        raise FileNotFoundError(f"Schematic file does not exist: {sch_file}")
    cli = _find_kicad_cli_path()
    if not cli:
        raise RuntimeError("kicad-cli not found.")

    cir_file = proj_dir / f"{proj_dir.name}.cir"
    completed = subprocess.run(
        [cli, "sch", "export", "netlist", "--format", "spice", "-o", str(cir_file), str(sch_file)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return {
        "ok": completed.returncode == 0 and cir_file.is_file(),
        "netlist_file": str(cir_file),
        "returncode": completed.returncode,
        "stderr": completed.stderr.strip(),
        "netlist_preview": cir_file.read_text(encoding="utf-8")[:1200] if cir_file.is_file() else "",
    }


_NGSPICE_WORKER_SCRIPT = r"""
import ctypes, json, os, sys

payload = json.loads(sys.stdin.read())
dll_path = payload["dll_path"]
lines = payload["lines"]
commands = payload["commands"]

os.add_dll_directory(os.path.dirname(dll_path))
lib = ctypes.CDLL(dll_path)

stdout_lines = []
stderr_lines = []

SENDCHAR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
SENDSTAT = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
CONTROLLEDEXIT = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_bool, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)

@SENDCHAR
def _send_char(msg, _id, _user):
    text = msg.decode("utf-8", errors="replace")
    if text.startswith("stderr "):
        stderr_lines.append(text[7:])
    elif text.startswith("stdout "):
        stdout_lines.append(text[7:])
    else:
        stdout_lines.append(text)
    return 0

@SENDSTAT
def _send_stat(_msg, _id, _user):
    return 0

@CONTROLLEDEXIT
def _ctrl_exit(_status, _imm, _quit, _id, _user):
    return 0

lib.ngSpice_Init(_send_char, _send_stat, _ctrl_exit, None, None, None, None)

c_lines = (ctypes.c_char_p * (len(lines) + 1))()
for idx, line in enumerate(lines):
    c_lines[idx] = line.encode("utf-8")
c_lines[len(lines)] = None

rc = lib.ngSpice_Circ(c_lines)
cmd_rcs = []
for cmd in commands:
    cmd_rcs.append(int(lib.ngSpice_Command(cmd.encode("utf-8"))))

print(json.dumps({
    "circ_rc": int(rc),
    "cmd_rcs": cmd_rcs,
    "stdout": "\n".join(stdout_lines),
    "stderr": "\n".join(stderr_lines),
}))
"""


def _parse_spice_op_values(stdout_text: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for line in stdout_text.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_().#+-]+)\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$", line)
        if m:
            try:
                values[m.group(1).lower()] = float(m.group(2))
            except ValueError:
                continue
    return values


def run_spice_sim(
    netlist_text: str,
    *,
    analysis: str = "op",
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    """Run an offline ngspice batch simulation (.op, .ac, or .tran) using KiCad 10's ngspice.dll."""
    cleaned = netlist_text.strip()
    if not cleaned:
        raise ValueError("netlist_text must not be empty.")
    norm_analysis = analysis.strip().lower().lstrip(".")
    if norm_analysis not in {"op", "ac", "tran"}:
        raise ValueError("analysis must be 'op', 'ac', or 'tran'.")

    lines = [line.rstrip() for line in cleaned.splitlines() if line.strip()]
    if not any(line.lower().startswith(".end") for line in lines):
        lines.append(".end")

    # Ensure analysis directive exists if user passed raw circuit without .op
    has_analysis = any(line.lower().startswith(f".{norm_analysis}") for line in lines)
    if not has_analysis and norm_analysis == "op":
        lines.insert(-1, ".op")

    ngspice_dll = _find_ngspice_dll()
    ngspice_cli = shutil.which("ngspice") or shutil.which("ngspice_con")

    if ngspice_dll is not None:
        commands = ["run", "print all"]
        worker_payload = json.dumps(
            {"dll_path": str(ngspice_dll), "lines": lines, "commands": commands}
        )
        completed = subprocess.run(
            [sys.executable, "-c", _NGSPICE_WORKER_SCRIPT],
            input=worker_payload,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if completed.returncode != 0:
            return {
                "ok": False,
                "engine": "kicad_ngspice_dll",
                "error": completed.stderr.strip() or completed.stdout.strip(),
            }
        data = json.loads(completed.stdout)
        parsed_vals = _parse_spice_op_values(data.get("stdout", ""))
        return {
            "ok": data.get("circ_rc") == 0 and all(rc == 0 for rc in data.get("cmd_rcs", [])),
            "engine": "kicad_ngspice_dll",
            "analysis": norm_analysis,
            "values": parsed_vals,
            "stdout": data.get("stdout", "")[:4000],
            "stderr": data.get("stderr", "")[:1500],
        }

    if ngspice_cli is not None:
        with tempfile.TemporaryDirectory() as tmp:
            cir_path = Path(tmp) / "sim.cir"
            cir_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            completed = subprocess.run(
                [ngspice_cli, "-b", str(cir_path)],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            parsed_vals = _parse_spice_op_values(completed.stdout)
            return {
                "ok": completed.returncode == 0,
                "engine": "ngspice_cli",
                "analysis": norm_analysis,
                "values": parsed_vals,
                "stdout": completed.stdout[:4000],
                "stderr": completed.stderr[:1500],
            }

    return {
        "ok": False,
        "engine": "none",
        "error": "Neither KiCad ngspice.dll nor ngspice CLI was found on this machine.",
    }


# ---------------------------------------------------------------------------
# Deterministic IPC-2221 Thermal & Power Integrity Auditor
# ---------------------------------------------------------------------------

def ipc2221_max_current_a(
    width_mm: float,
    copper_oz: float = 1.0,
    delta_t_c: float = 10.0,
    internal_layer: bool = False,
) -> float:
    """IPC-2221 steady-state trace current capacity (Amps)."""
    if width_mm <= 0 or copper_oz <= 0 or delta_t_c <= 0:
        raise ValueError("width_mm, copper_oz, and delta_t_c must be positive.")
    thickness_mil = 1.378 * copper_oz
    width_mil = width_mm * _MM_TO_MIL
    area_mil2 = width_mil * thickness_mil
    k = 0.024 if internal_layer else 0.048
    return k * (delta_t_c ** 0.44) * (area_mil2 ** 0.725)


def ipc2221_required_width_mm(
    current_a: float,
    copper_oz: float = 1.0,
    delta_t_c: float = 10.0,
    internal_layer: bool = False,
) -> float:
    """Minimum IPC-2221 copper trace width (mm) for a given current and temp rise."""
    if current_a <= 0:
        return 0.15
    k = 0.024 if internal_layer else 0.048
    area_mil2 = (current_a / (k * (delta_t_c ** 0.44))) ** (1.0 / 0.725)
    thickness_mil = 1.378 * copper_oz
    width_mil = area_mil2 / thickness_mil
    return round(width_mil / _MM_TO_MIL, 4)


_SEG_RE = re.compile(
    r'\(segment\s+\(start\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\)\s+'
    r'\(end\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\)\s+'
    r'\(width\s+(\d+(?:\.\d+)?)\)\s+\(layer\s+"([^"]+)"\)\s+\(net\s+(\d+)\)'
)
_VIA_RE = re.compile(
    r'\(via\s+\(at\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\)\s+'
    r'\(size\s+(\d+(?:\.\d+)?)\)\s+\(drill\s+(\d+(?:\.\d+)?)\)[\s\S]*?\(net\s+(\d+)\)'
)
_NET_DECL_RE = re.compile(r'\(net\s+(\d+)\s+"([^"]*)"\)')


def audit_power_and_thermal(
    project_name: str,
    net_current_map_a: dict[str, float],
    *,
    copper_oz: float = 1.0,
    max_temp_rise_c: float = 10.0,
    via_current_limit_a: float = 0.8,
) -> dict[str, Any]:
    """Audit PCB power tracks and vias against IPC-2221 current & voltage-drop limits."""
    proj_dir = project_path(project_name)
    board_file = proj_dir / f"{proj_dir.name}.kicad_pcb"
    if not board_file.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board_file}")

    pcb_text = board_file.read_text(encoding="utf-8")
    net_id_to_name = {int(m.group(1)): m.group(2) for m in _NET_DECL_RE.finditer(pcb_text)}
    name_to_net_id = {name: nid for nid, name in net_id_to_name.items()}

    findings: list[dict[str, Any]] = []
    net_summaries: dict[str, dict[str, Any]] = {}
    thickness_m = (1.378 * copper_oz / _MM_TO_MIL) * 1e-3
    rho_t = _COPPER_RESISTIVITY_20C * (1.0 + _COPPER_TEMPCO * max_temp_rise_c)

    for net_name, target_i in net_current_map_a.items():
        current_a = float(target_i)
        nid = name_to_net_id.get(net_name)
        if nid is None:
            findings.append(
                {
                    "severity": "warning",
                    "net": net_name,
                    "issue": f"Power net '{net_name}' not found in PCB net declarations.",
                }
            )
            continue

        total_length_mm = 0.0
        total_resistance_ohm = 0.0
        min_width_mm = float("inf")
        undersized_segments = 0
        segment_count = 0

        for m in _SEG_RE.finditer(pcb_text):
            if int(m.group(7)) != nid:
                continue
            segment_count += 1
            x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
            w_mm = float(m.group(5))
            layer = m.group(6)
            length_mm = math.hypot(x2 - x1, y2 - y1)
            total_length_mm += length_mm
            min_width_mm = min(min_width_mm, w_mm)

            internal = layer.startswith("In")
            cap_a = ipc2221_max_current_a(w_mm, copper_oz=copper_oz, delta_t_c=max_temp_rise_c, internal_layer=internal)
            req_w = ipc2221_required_width_mm(current_a, copper_oz=copper_oz, delta_t_c=max_temp_rise_c, internal_layer=internal)
            area_m2 = (w_mm * 1e-3) * thickness_m
            if area_m2 > 0:
                total_resistance_ohm += rho_t * (length_mm * 1e-3) / area_m2

            if cap_a < current_a:
                undersized_segments += 1
                findings.append(
                    {
                        "severity": "error",
                        "net": net_name,
                        "layer": layer,
                        "width_mm": w_mm,
                        "capacity_a": round(cap_a, 3),
                        "required_current_a": current_a,
                        "recommended_min_width_mm": req_w,
                        "at_mm": [round(x1, 2), round(y1, 2)],
                    }
                )

        via_count = sum(1 for m in _VIA_RE.finditer(pcb_text) if int(m.group(5)) == nid)
        req_vias = math.ceil(current_a / via_current_limit_a) if current_a > 0 else 0
        if via_count > 0 and via_count < req_vias:
            findings.append(
                {
                    "severity": "warning",
                    "net": net_name,
                    "issue": f"Only {via_count} vias on {net_name} for {current_a:.2f} A (recommend >= {req_vias} parallel vias at {via_current_limit_a} A/via).",
                }
            )

        v_drop_mv = round(current_a * total_resistance_ohm * 1000.0, 2)
        net_summaries[net_name] = {
            "required_current_a": current_a,
            "segment_count": segment_count,
            "via_count": via_count,
            "total_track_length_mm": round(total_length_mm, 2),
            "min_track_width_mm": None if min_width_mm == float("inf") else round(min_width_mm, 4),
            "estimated_dc_drop_mv": v_drop_mv,
            "undersized_segments": undersized_segments,
            "recommended_ext_width_mm": ipc2221_required_width_mm(
                current_a, copper_oz=copper_oz, delta_t_c=max_temp_rise_c, internal_layer=False
            ),
        }

    error_count = sum(1 for f in findings if f.get("severity") == "error")
    return {
        "board_file": str(board_file),
        "copper_oz": copper_oz,
        "max_temp_rise_c": max_temp_rise_c,
        "passed": error_count == 0,
        "error_count": error_count,
        "warning_count": sum(1 for f in findings if f.get("severity") == "warning"),
        "net_summaries": net_summaries,
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# Hierarchical Multi-Sheet Schematic Authoring
# ---------------------------------------------------------------------------

def create_hierarchical_sheet(
    project_name: str,
    sheet_name: str,
    filename: str,
    *,
    x_mm: float = 50.8,
    y_mm: float = 50.8,
    width_mm: float = 35.56,
    height_mm: float = 25.4,
    pins: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Create a KiCad 10 hierarchical sub-sheet and insert its sheet symbol into the root schematic."""
    proj_dir = project_path(project_name)
    root_sch = proj_dir / f"{proj_dir.name}.kicad_sch"
    if not root_sch.is_file():
        raise FileNotFoundError(f"Root schematic does not exist: {root_sch}")

    clean_fname = filename.strip()
    if not clean_fname.endswith(".kicad_sch"):
        clean_fname += ".kicad_sch"
    if "/" in clean_fname or "\\" in clean_fname or ".." in clean_fname:
        raise ValueError("Hierarchical sheet filename must be a simple filename inside the project directory.")

    sub_sch = proj_dir / clean_fname
    pin_list = pins or []

    # Build child sub-sheet with matching hierarchical labels on 100-mil grid
    child_uuid = str(uuid.uuid4())
    hlabel_blocks: list[str] = []
    sheet_pin_blocks: list[str] = []

    snap = lambda v: round(round(v / 2.54) * 2.54, 2)
    sx, sy = snap(x_mm), snap(y_mm)
    sw = max(25.4, snap(width_mm))
    sh = max(15.24, snap(max(height_mm, (len(pin_list) + 2) * 2.54)))

    for idx, pin in enumerate(pin_list):
        pname = str(pin.get("name") or f"PIN{idx + 1}").strip()
        direction = str(pin.get("direction") or "bidirectional").strip().lower()
        if direction not in {"input", "output", "bidirectional", "tri_state", "passive"}:
            direction = "bidirectional"
        py = snap(sy + 2.54 * (idx + 1))
        px = sx if direction == "input" else round(sx + sw, 2)
        angle = 180 if direction == "input" else 0
        sheet_pin_blocks.append(
            f'\t\t(pin "{pname}" {direction}\n'
            f'\t\t\t(at {px:.2f} {py:.2f} {angle})\n'
            f'\t\t\t(effects (font (size 1.27 1.27)) (justify {"left" if direction == "input" else "right"}))\n'
            f'\t\t\t(uuid "{uuid.uuid4()}")\n'
            '\t\t)'
        )
        hl_x = 30.48 if direction == "input" else 152.40
        hl_y = round(30.48 + 5.08 * idx, 2)
        hl_angle = 180 if direction == "input" else 0
        hlabel_blocks.append(
            f'\t(hierarchical_label "{pname}"\n'
            f'\t\t(shape {direction})\n'
            f'\t\t(at {hl_x:.2f} {hl_y:.2f} {hl_angle})\n'
            f'\t\t(effects (font (size 1.27 1.27)))\n'
            f'\t\t(uuid "{uuid.uuid4()}")\n'
            '\t)'
        )

    sub_content = (
        '(kicad_sch\n'
        '\t(version 20250114)\n'
        '\t(generator "kicad_mcp_verification_engine")\n'
        '\t(generator_version "10.0")\n'
        f'\t(uuid "{child_uuid}")\n'
        '\t(paper "A4")\n'
        '\t(lib_symbols)\n'
        + ("\n".join(hlabel_blocks) + "\n" if hlabel_blocks else "")
        + '\t(sheet_instances\n'
        '\t\t(path "/"\n'
        '\t\t\t(page "2")\n'
        '\t\t)\n'
        '\t)\n'
        ')\n'
    )
    sub_sch.write_text(sub_content, encoding="utf-8")

    # Insert (sheet ...) block into parent schematic before closing paren
    sheet_uuid = str(uuid.uuid4())
    sheet_block = (
        f'\t(sheet\n'
        f'\t\t(at {sx:.2f} {sy:.2f})\n'
        f'\t\t(size {sw:.2f} {sh:.2f})\n'
        '\t\t(exclude_from_sim no)\n'
        '\t\t(in_bom yes)\n'
        '\t\t(on_board yes)\n'
        '\t\t(dnp no)\n'
        '\t\t(stroke (width 0.1524) (type solid))\n'
        '\t\t(fill (color 0 0 0 0.0000))\n'
        f'\t\t(uuid "{sheet_uuid}")\n'
        f'\t\t(property "Sheetname" "{sheet_name}" (at {sx:.2f} {sy - 1.27:.2f} 0) (effects (font (size 1.27 1.27)) (justify left bottom)))\n'
        f'\t\t(property "Sheetfile" "{clean_fname}" (at {sx:.2f} {sy + sh + 1.27:.2f} 0) (effects (font (size 1.27 1.27)) (justify left top)))\n'
        + ("\n".join(sheet_pin_blocks) + "\n" if sheet_pin_blocks else "")
        + '\t)'
    )
    root_text = root_sch.read_text(encoding="utf-8")
    close_idx = root_text.rfind(")")
    if close_idx < 0:
        raise ValueError(f"Malformed root schematic: {root_sch}")
    updated_root = root_text[:close_idx] + "\n" + sheet_block + "\n)\n"
    root_sch.write_text(updated_root, encoding="utf-8")

    return {
        "root_schematic": str(root_sch),
        "sub_schematic": str(sub_sch),
        "sheet_name": sheet_name,
        "sheet_file": clean_fname,
        "pin_count": len(pin_list),
        "sheet_bounds_mm": [sx, sy, sw, sh],
    }


# ---------------------------------------------------------------------------
# Visual Layout Critic (SVG + PDF->PNG Rasterizer + Local VLM Vision Critique)
# ---------------------------------------------------------------------------

def _render_pdf_to_pngs(pdf_path: Path, out_dir: Path, scale: float = 2.0, max_pages: int = 2) -> list[Path]:
    """Render PDF pages to PNGs using pypdfium2 + Pillow (100% offline)."""
    import pypdfium2 as pdfium  # local import so optional dependency never breaks startup

    pngs: list[Path] = []
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for idx in range(min(len(doc), max(1, max_pages))):
            page = doc[idx]
            bitmap = page.render(scale=scale)
            pil_img = bitmap.to_pil()
            # Keep image within 1280px max edge for fast 4 GB VRAM VLM inference
            pil_img.thumbnail((1280, 1280))
            out_png = out_dir / f"{pdf_path.stem}_page{idx + 1}.png"
            pil_img.save(str(out_png), format="PNG")
            pngs.append(out_png)
    finally:
        doc.close()
    return pngs


def _query_local_vlm_critic(
    png_path: Path,
    target: str,
    model: str = "qwen3.5:2b",
    ollama_host: str = "http://127.0.0.1:11434",
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Send a rendered PNG to local Ollama VLM (localhost only) for visual layout critique."""
    b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
    prompt = (
        f"You are a KiCad 10 visual PCB/schematic layout critic inspecting '{target}'. "
        "Check strictly for: (1) overlapping Reference/Value text, (2) text crossing wires or pads, "
        "(3) missing Pin 1 polarity dots/cathode markers, (4) cramped decoupling caps or dense clutter, "
        "(5) silkscreen clipping board edges. Reply concisely with PASS or ISSUES followed by bullet points."
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt, "images": [b64]}],
        "stream": False,
        "think": False,
        "options": {"num_ctx": 4096, "temperature": 0.1},
    }
    req = urllib.request.Request(
        f"{ollama_host.rstrip('/')}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = data.get("message") or {}
    return {
        "model": model,
        "image": str(png_path),
        "critique": str(msg.get("content") or "").strip(),
    }


def inspect_visual_layout(
    project_name: str,
    target: str = "schematic",
    *,
    render_png: bool = False,
    use_vlm: bool = False,
    vlm_model: str = "qwen3.5:2b",
) -> dict[str, Any]:
    """Export schematic/PCB SVG (+ optional PNG raster & local qwen3.5 VLM visual critique)."""
    proj_dir = project_path(project_name)
    norm_target = target.strip().lower()
    if norm_target not in {"schematic", "pcb_front", "pcb_back"}:
        raise ValueError("target must be 'schematic', 'pcb_front', or 'pcb_back'.")
    cli = _find_kicad_cli_path()
    if not cli:
        raise RuntimeError("kicad-cli not found.")

    out_dir = proj_dir / "visual_audit"
    out_dir.mkdir(parents=True, exist_ok=True)

    if norm_target == "schematic":
        src = proj_dir / f"{proj_dir.name}.kicad_sch"
        if not src.is_file():
            raise FileNotFoundError(f"Schematic not found: {src}")
        svg_cmd = [cli, "sch", "export", "svg", "-o", str(out_dir), str(src)]
        pdf_file = out_dir / f"{proj_dir.name}_schematic.pdf"
        pdf_cmd = [cli, "sch", "export", "pdf", "-o", str(pdf_file), str(src)]
    else:
        src = proj_dir / f"{proj_dir.name}.kicad_pcb"
        if not src.is_file():
            raise FileNotFoundError(f"PCB not found: {src}")
        layers = (
            "F.Cu,F.SilkS,F.Fab,Edge.Cuts"
            if norm_target == "pcb_front"
            else "B.Cu,B.SilkS,B.Fab,Edge.Cuts"
        )
        svg_file = out_dir / f"{proj_dir.name}_{norm_target}.svg"
        svg_cmd = [cli, "pcb", "export", "svg", "--layers", layers, "-o", str(svg_file), str(src)]
        pdf_file = out_dir / f"{proj_dir.name}_{norm_target}.pdf"
        pdf_cmd = [cli, "pcb", "export", "pdf", "--layers", layers, "-o", str(pdf_file), str(src)]

    completed = subprocess.run(svg_cmd, capture_output=True, text=True, timeout=30, check=False)
    svgs = sorted(out_dir.glob("*.svg"))
    svg_summaries: list[dict[str, Any]] = []
    for svg in svgs:
        text = svg.read_text(encoding="utf-8", errors="replace")
        svg_summaries.append(
            {
                "file": str(svg),
                "size_bytes": svg.stat().st_size,
                "path_elements": text.count("<path"),
                "text_elements": text.count("<text"),
            }
        )

    png_files: list[str] = []
    vlm_reviews: list[dict[str, Any]] = []
    vlm_error = ""
    if render_png or use_vlm:
        pdf_res = subprocess.run(pdf_cmd, capture_output=True, text=True, timeout=30, check=False)
        if pdf_res.returncode == 0 and pdf_file.is_file():
            try:
                rendered = _render_pdf_to_pngs(pdf_file, out_dir)
                png_files = [str(p) for p in rendered]
                if use_vlm and rendered:
                    vlm_reviews.append(
                        _query_local_vlm_critic(rendered[0], target=norm_target, model=vlm_model)
                    )
            except Exception as exc:
                vlm_error = f"{type(exc).__name__}: {exc}"

    return {
        "ok": completed.returncode == 0 and len(svgs) > 0,
        "target": norm_target,
        "output_dir": str(out_dir),
        "svg_files": svg_summaries,
        "png_files": png_files,
        "vlm_reviews": vlm_reviews,
        "vlm_error": vlm_error,
        "stderr": completed.stderr.strip(),
        "checklist": [
            "Check for overlapping Reference/Value silkscreen text",
            "Verify Pin 1 polarity dots and diode cathode bands are visible after assembly",
            "Verify decoupling caps are within 2-3 mm of IC VDD/GND pins",
            "Verify silkscreen does not clip board edge or exposed solder pads",
        ],
    }
