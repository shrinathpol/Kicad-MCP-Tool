from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import uuid
from typing import Any

import networkx as nx

from .core import project_path

_SPEED_OF_LIGHT_MM_S = 2.99792458e11  # mm/s


def _microstrip_z0(w_mm: float, h_mm: float, t_mm: float, er: float) -> float:
    """Hammerstad-Jensen microstrip characteristic impedance (Ohms)."""
    if w_mm <= 0 or h_mm <= 0 or er <= 1.0:
        raise ValueError("w_mm, h_mm must be > 0 and er must be > 1.0.")
    # Effective width accounting for finite copper thickness t
    if t_mm > 0:
        we_mm = w_mm + (t_mm / math.pi) * (1.0 + math.log(2.0 * h_mm / t_mm))
    else:
        we_mm = w_mm
    u = we_mm / h_mm
    # Effective dielectric constant
    a = 1.0 + (1.0 / 49.0) * math.log((u**4 + (u / 52.0) ** 2) / (u**4 + 0.432)) + (
        1.0 / 18.7
    ) * math.log(1.0 + (u / 18.1) ** 3)
    b = 0.564 * ((er - 0.9) / (er + 3.0)) ** 0.053
    eeff = 0.5 * (er + 1.0) + 0.5 * (er - 1.0) * (1.0 + 10.0 / u) ** (-a * b)

    f_u = 6.0 + (2.0 * math.pi - 6.0) * math.exp(-((30.666 / u) ** 0.7528))
    z0 = (60.0 / math.sqrt(eeff)) * math.log(f_u / u + math.sqrt(1.0 + (2.0 / u) ** 2))
    return z0


def _coupled_microstrip_zdiff(
    w_mm: float, s_mm: float, h_mm: float, t_mm: float, er: float
) -> float:
    """Approximate edge-coupled microstrip differential impedance (Ohms)."""
    z0 = _microstrip_z0(w_mm, h_mm, t_mm, er)
    # Kirschning-Jansen / IPC-2141 first-order coupling factor
    coupling = 0.48 * math.exp(-0.96 * (s_mm / h_mm))
    return 2.0 * z0 * (1.0 - coupling)


def _solve_width_for_target(
    fn: Any,
    target_ohm: float,
    low_mm: float = 0.05,
    high_mm: float = 10.0,
    iterations: int = 48,
) -> float:
    lo, hi = low_mm, high_mm
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        val = fn(mid)
        if val > target_ohm:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def calculate_controlled_impedance(
    target_ohm: float = 50.0,
    dielectric_height_mm: float = 0.21,
    er: float = 4.6,
    copper_thickness_mm: float = 0.035,
    mode: str = "microstrip",
    diff_gap_mm: float = 0.15,
    project_name: str | None = None,
    netclass_name: str | None = None,
) -> dict[str, Any]:
    """Solve controlled-impedance trace width (50 Ohm RF or 90/100 Ohm diff pairs).

    Optionally writes the solved netclass into ``<project_name>.kicad_pro``.
    """
    if not 10.0 <= target_ohm <= 200.0:
        raise ValueError("target_ohm must be between 10 and 200 Ohms.")
    if not 0.02 <= dielectric_height_mm <= 5.0:
        raise ValueError("dielectric_height_mm must be between 0.02 and 5.0 mm.")
    if not 1.1 <= er <= 15.0:
        raise ValueError("er must be between 1.1 and 15.0.")
    if not 0.0 <= copper_thickness_mm <= 0.25:
        raise ValueError("copper_thickness_mm must be between 0.0 and 0.25 mm.")

    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"microstrip", "diff_microstrip"}:
        raise ValueError("mode must be 'microstrip' or 'diff_microstrip'.")

    if normalized_mode == "microstrip":
        width_mm = _solve_width_for_target(
            lambda w: _microstrip_z0(w, dielectric_height_mm, copper_thickness_mm, er),
            target_ohm,
        )
        achieved_ohm = _microstrip_z0(width_mm, dielectric_height_mm, copper_thickness_mm, er)
        result: dict[str, Any] = {
            "mode": "microstrip",
            "target_ohm": round(target_ohm, 2),
            "achieved_ohm": round(achieved_ohm, 2),
            "trace_width_mm": round(width_mm, 4),
            "dielectric_height_mm": dielectric_height_mm,
            "er": er,
            "copper_thickness_mm": copper_thickness_mm,
            "model": "Hammerstad-Jensen microstrip",
        }
    else:
        if not 0.05 <= diff_gap_mm <= 2.0:
            raise ValueError("diff_gap_mm must be between 0.05 and 2.0 mm.")
        width_mm = _solve_width_for_target(
            lambda w: _coupled_microstrip_zdiff(
                w, diff_gap_mm, dielectric_height_mm, copper_thickness_mm, er
            ),
            target_ohm,
        )
        achieved_ohm = _coupled_microstrip_zdiff(
            width_mm, diff_gap_mm, dielectric_height_mm, copper_thickness_mm, er
        )
        result = {
            "mode": "diff_microstrip",
            "target_ohm": round(target_ohm, 2),
            "achieved_ohm": round(achieved_ohm, 2),
            "trace_width_mm": round(width_mm, 4),
            "diff_pair_gap_mm": round(diff_gap_mm, 4),
            "dielectric_height_mm": dielectric_height_mm,
            "er": er,
            "copper_thickness_mm": copper_thickness_mm,
            "model": "Edge-coupled microstrip (Hammerstad-Jensen + Kirschning-Jansen)",
        }

    if project_name:
        proj_dir = project_path(project_name)
        pro_file = proj_dir / f"{proj_dir.name}.kicad_pro"
        if not pro_file.is_file():
            raise FileNotFoundError(f"Project file does not exist: {pro_file}")
        pro_data = json.loads(pro_file.read_text(encoding="utf-8"))
        net_settings = pro_data.setdefault("net_settings", {})
        classes = net_settings.setdefault("classes", [])
        cls_name = netclass_name or (
            f"RF_{int(round(target_ohm))}Ohm"
            if normalized_mode == "microstrip"
            else f"Diff_{int(round(target_ohm))}Ohm"
        )
        new_entry = {
            "name": cls_name,
            "track_width": round(width_mm, 4),
            "clearance": round(max(0.15, width_mm * 0.5), 4),
            "via_diameter": 0.6,
            "via_drill": 0.3,
        }
        if normalized_mode == "diff_microstrip":
            new_entry["diff_pair_width"] = round(width_mm, 4)
            new_entry["diff_pair_gap"] = round(diff_gap_mm, 4)

        replaced = False
        for idx, existing in enumerate(classes):
            if isinstance(existing, dict) and existing.get("name") == cls_name:
                classes[idx].update(new_entry)
                replaced = True
                break
        if not replaced:
            classes.append(new_entry)
        pro_file.write_text(json.dumps(pro_data, indent=2), encoding="utf-8")
        result["applied_netclass"] = cls_name
        result["project_file"] = str(pro_file)

    result["note"] = (
        "Confirm final impedance with your board fabricator's exact prepreg stackup "
        "and controlled-impedance coupon before fabrication."
    )
    return result


# ---------------------------------------------------------------------------
# S-expression PCB parser helpers (footprints, nets, board outline)
# ---------------------------------------------------------------------------

_FP_START_RE = re.compile(r"\(footprint\s+")
_AT_RE = re.compile(r"\(at\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)(?:\s+(-?\d+(?:\.\d+)?))?\)")
_REF_RE = re.compile(r'\(property\s+"Reference"\s+"([^"]+)"')
_VAL_RE = re.compile(r'\(property\s+"Value"\s+"([^"]+)"')
_NET_RE = re.compile(r'\(net\s+(\d+)\s+"([^"]*)"\)')
_RECT_EDGE_RE = re.compile(
    r'\(gr_rect\s+\(start\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\)\s+'
    r'\(end\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\)[\s\S]*?\(layer\s+"Edge\.Cuts"\)'
)


def _find_matching_paren(text: str, start_idx: int) -> int:
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _extract_board_footprints(pcb_text: str) -> list[dict[str, Any]]:
    footprints: list[dict[str, Any]] = []
    pos = 0
    while True:
        match = _FP_START_RE.search(pcb_text, pos)
        if not match:
            break
        end_idx = _find_matching_paren(pcb_text, match.start())
        if end_idx < 0:
            break
        block = pcb_text[match.start() : end_idx + 1]
        at_match = _AT_RE.search(block)
        ref_match = _REF_RE.search(block)
        val_match = _VAL_RE.search(block)
        nets = sorted(
            {
                m.group(2)
                for m in _NET_RE.finditer(block)
                if m.group(2) and m.group(2) != "unconnected"
            }
        )
        if at_match and ref_match:
            footprints.append(
                {
                    "reference": ref_match.group(1),
                    "value": val_match.group(1) if val_match else "",
                    "x_mm": float(at_match.group(1)),
                    "y_mm": float(at_match.group(2)),
                    "rotation": float(at_match.group(3)) if at_match.group(3) else 0.0,
                    "nets": nets,
                    "start_idx": match.start(),
                    "end_idx": end_idx + 1,
                    "at_span": (match.start() + at_match.start(), match.start() + at_match.end()),
                }
            )
        pos = end_idx + 1
    return footprints


def _extract_board_bounds(pcb_text: str, footprints: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    rect = _RECT_EDGE_RE.search(pcb_text)
    if rect:
        x1, y1, x2, y2 = (float(rect.group(i)) for i in range(1, 5))
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
    if footprints:
        xs = [fp["x_mm"] for fp in footprints]
        ys = [fp["y_mm"] for fp in footprints]
        return min(xs) - 10.0, min(ys) - 10.0, max(xs) + 10.0, max(ys) + 10.0
    return 0.0, 0.0, 100.0, 80.0


def _classify_domain(ref: str, value: str) -> str:
    r = ref.upper()
    v = value.upper()
    if any(k in v for k in ("ESP32", "NRF52", "STM32", "RF", "ANT", "CH340", "CP210")):
        return "MCU_RF"
    if any(k in v for k in ("LM2596", "MP1584", "AMS1117", "BUCK", "BOOST", "LDO", "BATT", "SS34", "FUSE")):
        return "Power_Switch"
    if any(k in v for k in ("TDA", "TPA", "PCM5102", "DAC", "AMP", "AUDIO", "OPAMP")):
        return "Audio_Analog"
    if r.startswith(("J", "SW", "H", "USB", "BT")):
        return "User_IO"
    return "General"


def _is_anchor_component(ref: str, value: str, locked_refs: set[str]) -> bool:
    if ref in locked_refs:
        return True
    r = ref.upper()
    v = value.upper()
    return r.startswith(("J", "H", "SW")) or "USB" in v or "MOUNT" in v


def _compute_hpwl(
    positions: dict[str, tuple[float, float]],
    net_to_refs: dict[str, list[str]],
    net_weights: dict[str, float],
) -> float:
    total = 0.0
    for net, refs in net_to_refs.items():
        if len(refs) < 2:
            continue
        xs = [positions[r][0] for r in refs if r in positions]
        ys = [positions[r][1] for r in refs if r in positions]
        if len(xs) >= 2:
            total += net_weights.get(net, 1.0) * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
    return total


def optimize_placement(
    project_name: str,
    *,
    locked_refs: list[str] | None = None,
    margin_mm: float = 4.0,
    min_spacing_mm: float = 3.5,
    iterations: int = 250,
    apply_changes: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Functional & EMI-aware HPWL simulated-annealing placement optimizer.

    Locks mechanical/edge anchors (connectors, switches, mounting holes, plus
    ``locked_refs``), clusters components by netlist connectivity, pulls bypass
    capacitors close to IC pins, and minimizes weighted HPWL + overlap energy.
    """
    proj_dir = project_path(project_name)
    board_file = proj_dir / f"{proj_dir.name}.kicad_pcb"
    if not board_file.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board_file}")

    pcb_text = board_file.read_text(encoding="utf-8")
    footprints = _extract_board_footprints(pcb_text)
    if len(footprints) < 2:
        return {
            "board_file": str(board_file),
            "footprint_count": len(footprints),
            "applied": False,
            "note": "Need at least 2 footprints to optimize placement.",
        }

    min_x, min_y, max_x, max_y = _extract_board_bounds(pcb_text, footprints)
    lo_x, hi_x = min_x + margin_mm, max_x - margin_mm
    lo_y, hi_y = min_y + margin_mm, max_y - margin_mm
    if lo_x >= hi_x or lo_y >= hi_y:
        lo_x, hi_x = min_x + 1.0, max_x - 1.0
        lo_y, hi_y = min_y + 1.0, max_y - 1.0

    explicit_locks = set(locked_refs or [])
    locked: set[str] = set()
    movable: list[str] = []
    positions: dict[str, tuple[float, float]] = {}
    domains: dict[str, str] = {}
    net_to_refs: dict[str, list[str]] = {}

    graph = nx.Graph()
    for fp in footprints:
        ref = fp["reference"]
        positions[ref] = (fp["x_mm"], fp["y_mm"])
        domains[ref] = _classify_domain(ref, fp["value"])
        graph.add_node(ref, domain=domains[ref])
        if _is_anchor_component(ref, fp["value"], explicit_locks):
            locked.add(ref)
        else:
            movable.append(ref)
        for net in fp["nets"]:
            net_to_refs.setdefault(net, []).append(ref)

    net_weights: dict[str, float] = {}
    for net, refs in net_to_refs.items():
        # Skip massive global GND/power nets from dominating HPWL; weight local signal & decouple nets higher
        if len(refs) > 8 and any(tok in net.upper() for tok in ("GND", "VCC", "3V3", "5V", "BATT")):
            net_weights[net] = 0.25
        elif any(r.startswith("C") for r in refs) and any(r.startswith("U") for r in refs):
            net_weights[net] = 4.0
        else:
            net_weights[net] = 1.5
        for i, a in enumerate(refs):
            for b in refs[i + 1 :]:
                graph.add_edge(a, b, weight=net_weights[net])

    initial_hpwl = _compute_hpwl(positions, net_to_refs, net_weights)

    def _energy(pos_map: dict[str, tuple[float, float]]) -> float:
        e = _compute_hpwl(pos_map, net_to_refs, net_weights)
        refs_list = list(pos_map.keys())
        # Courtyard overlap penalty + EMI domain separation
        for i in range(len(refs_list)):
            ra = refs_list[i]
            xa, ya = pos_map[ra]
            da = domains[ra]
            for j in range(i + 1, len(refs_list)):
                rb = refs_list[j]
                xb, yb = pos_map[rb]
                dist = math.hypot(xa - xb, ya - yb)
                if dist < min_spacing_mm:
                    e += 25.0 * (min_spacing_mm - dist) ** 2
                # EMI separation between switching power and analog/RF
                db = domains[rb]
                if (da == "Power_Switch" and db in {"Audio_Analog", "MCU_RF"}) or (
                    db == "Power_Switch" and da in {"Audio_Analog", "MCU_RF"}
                ):
                    if dist < 12.0:
                        e += 5.0 * (12.0 - dist)
        return e

    rng = random.Random(seed)
    best_pos = dict(positions)
    curr_pos = dict(positions)
    curr_e = _energy(curr_pos)
    best_e = curr_e

    span_x = max(5.0, hi_x - lo_x)
    span_y = max(5.0, hi_y - lo_y)

    if movable:
        for step in range(max(1, iterations)):
            temp = max(0.05, 1.0 - step / max(1, iterations))
            ref = rng.choice(movable)
            old_x, old_y = curr_pos[ref]
            step_scale = 0.25 * temp
            new_x = min(hi_x, max(lo_x, old_x + rng.uniform(-span_x * step_scale, span_x * step_scale)))
            new_y = min(hi_y, max(lo_y, old_y + rng.uniform(-span_y * step_scale, span_y * step_scale)))
            # Snap to 0.5 mm placement grid
            new_x = round(new_x * 2.0) / 2.0
            new_y = round(new_y * 2.0) / 2.0
            curr_pos[ref] = (new_x, new_y)
            cand_e = _energy(curr_pos)
            delta = cand_e - curr_e
            if delta <= 0 or rng.random() < math.exp(-delta / max(0.1, temp * 10.0)):
                curr_e = cand_e
                if cand_e < best_e:
                    best_e = cand_e
                    best_pos = dict(curr_pos)
            else:
                curr_pos[ref] = (old_x, old_y)

    final_hpwl = _compute_hpwl(best_pos, net_to_refs, net_weights)
    moves: list[dict[str, Any]] = []
    for fp in footprints:
        ref = fp["reference"]
        nx_mm, ny_mm = best_pos[ref]
        if abs(nx_mm - fp["x_mm"]) > 0.01 or abs(ny_mm - fp["y_mm"]) > 0.01:
            moves.append(
                {
                    "reference": ref,
                    "domain": domains[ref],
                    "from": [round(fp["x_mm"], 3), round(fp["y_mm"], 3)],
                    "to": [round(nx_mm, 3), round(ny_mm, 3)],
                }
            )

    if apply_changes and moves:
        # Apply replacements from end to start so character offsets remain valid
        updated = pcb_text
        for fp in sorted(footprints, key=lambda item: item["at_span"][0], reverse=True):
            ref = fp["reference"]
            nx_mm, ny_mm = best_pos[ref]
            if abs(nx_mm - fp["x_mm"]) <= 0.01 and abs(ny_mm - fp["y_mm"]) <= 0.01:
                continue
            start_at, end_at = fp["at_span"]
            rot = fp["rotation"]
            replacement = (
                f"(at {nx_mm:.4g} {ny_mm:.4g} {rot:.4g})"
                if abs(rot) > 1e-6
                else f"(at {nx_mm:.4g} {ny_mm:.4g})"
            )
            updated = updated[:start_at] + replacement + updated[end_at:]
        board_file.write_text(updated, encoding="utf-8")

    improvement_pct = (
        round(((initial_hpwl - final_hpwl) / initial_hpwl) * 100.0, 2)
        if initial_hpwl > 1e-6
        else 0.0
    )
    return {
        "board_file": str(board_file),
        "footprint_count": len(footprints),
        "locked_anchors": sorted(locked),
        "movable_count": len(movable),
        "initial_weighted_hpwl_mm": round(initial_hpwl, 2),
        "final_weighted_hpwl_mm": round(final_hpwl, 2),
        "hpwl_reduction_percent": improvement_pct,
        "proposed_moves": moves,
        "applied": bool(apply_changes and moves),
    }


def add_copper_zone_and_stitching(
    project_name: str,
    *,
    net_name: str = "GND",
    layers: list[str] | None = None,
    clearance_mm: float = 0.25,
    edge_inset_mm: float = 0.5,
    add_via_stitching: bool = True,
    max_freq_ghz: float = 2.4,
    via_pitch_mm: float | None = None,
    via_diameter_mm: float = 0.6,
    via_drill_mm: float = 0.3,
    keepout_box_mm: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Add deterministic copper pour zones, optional RF keepout, and GND via stitching.

    Writes valid KiCad 10 S-expression ``(zone ...)`` and ``(via ...)`` entries
    into ``<project_name>.kicad_pcb`` while avoiding footprint centers and any
    specified ``keepout_box_mm = (x1, y1, x2, y2)``.
    """
    proj_dir = project_path(project_name)
    board_file = proj_dir / f"{proj_dir.name}.kicad_pcb"
    if not board_file.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board_file}")

    pcb_text = board_file.read_text(encoding="utf-8")
    footprints = _extract_board_footprints(pcb_text)
    min_x, min_y, max_x, max_y = _extract_board_bounds(pcb_text, footprints)
    target_layers = layers or (["F.Cu", "B.Cu"] if add_via_stitching else ["B.Cu"])

    # Ensure net exists in board header
    net_id = None
    for match in re.finditer(r'\(net\s+(\d+)\s+"([^"]*)"\)', pcb_text):
        if match.group(2) == net_name:
            net_id = int(match.group(1))
            break
    if net_id is None:
        existing_ids = [int(m.group(1)) for m in re.finditer(r'\(net\s+(\d+)\s+"', pcb_text)]
        net_id = (max(existing_ids) + 1) if existing_ids else 1
        insert_after = re.search(r'\(net\s+\d+\s+"[^"]*"\)', pcb_text)
        net_decl = f'\n\t(net {net_id} "{net_name}")'
        if insert_after:
            pcb_text = (
                pcb_text[: insert_after.end()] + net_decl + pcb_text[insert_after.end() :]
            )

    zx1 = round(min_x + edge_inset_mm, 3)
    zy1 = round(min_y + edge_inset_mm, 3)
    zx2 = round(max_x - edge_inset_mm, 3)
    zy2 = round(max_y - edge_inset_mm, 3)
    if zx1 >= zx2 or zy1 >= zy2:
        raise ValueError("Board outline is too small for the requested edge_inset_mm.")

    additions: list[str] = []
    for layer in target_layers:
        zone_uuid = str(uuid.uuid4())
        additions.append(
            f'\t(zone\n'
            f'\t\t(net {net_id})\n'
            f'\t\t(net_name "{net_name}")\n'
            f'\t\t(layer "{layer}")\n'
            f'\t\t(uuid "{zone_uuid}")\n'
            f'\t\t(hatch edge 0.5)\n'
            f'\t\t(connect_pads (clearance {clearance_mm:.3f}))\n'
            f'\t\t(min_thickness 0.2)\n'
            f'\t\t(fill (thermal_gap 0.3) (thermal_bridge_width 0.35))\n'
            f'\t\t(polygon\n'
            f'\t\t\t(pts\n'
            f'\t\t\t\t(xy {zx1} {zy1}) (xy {zx2} {zy1}) (xy {zx2} {zy2}) (xy {zx1} {zy2})\n'
            f'\t\t\t)\n'
            f'\t\t)\n'
            f'\t)'
        )

    keepout_added = False
    kx1 = ky1 = kx2 = ky2 = 0.0
    if keepout_box_mm is not None:
        kx1, ky1, kx2, ky2 = (
            min(keepout_box_mm[0], keepout_box_mm[2]),
            min(keepout_box_mm[1], keepout_box_mm[3]),
            max(keepout_box_mm[0], keepout_box_mm[2]),
            max(keepout_box_mm[1], keepout_box_mm[3]),
        )
        ko_uuid = str(uuid.uuid4())
        additions.append(
            f'\t(zone\n'
            f'\t\t(net 0)\n'
            f'\t\t(net_name "")\n'
            f'\t\t(layers "F&B.Cu")\n'
            f'\t\t(uuid "{ko_uuid}")\n'
            f'\t\t(hatch edge 0.5)\n'
            f'\t\t(keepout\n'
            f'\t\t\t(tracks not_allowed)\n'
            f'\t\t\t(vias not_allowed)\n'
            f'\t\t\t(pads not_allowed)\n'
            f'\t\t\t(copperpour not_allowed)\n'
            f'\t\t\t(footprints not_allowed)\n'
            f'\t\t)\n'
            f'\t\t(polygon\n'
            f'\t\t\t(pts\n'
            f'\t\t\t\t(xy {kx1:.3f} {ky1:.3f}) (xy {kx2:.3f} {ky1:.3f}) '
            f'(xy {kx2:.3f} {ky2:.3f}) (xy {kx1:.3f} {ky2:.3f})\n'
            f'\t\t\t)\n'
            f'\t\t)\n'
            f'\t)'
        )
        keepout_added = True

    # Compute lambda/20 stitching pitch in FR-4 (er ~ 4.4 => v_p ~ c / sqrt(4.4))
    if via_pitch_mm is None:
        freq_hz = max(0.1, float(max_freq_ghz)) * 1e9
        wavelength_mm = (_SPEED_OF_LIGHT_MM_S / math.sqrt(4.4)) / freq_hz
        computed_pitch = round(max(1.5, min(6.0, wavelength_mm / 20.0)), 2)
    else:
        computed_pitch = max(1.0, float(via_pitch_mm))

    vias_added = 0
    if add_via_stitching:
        margin = max(edge_inset_mm + 1.0, 1.5)
        x = min_x + margin
        while x <= max_x - margin + 1e-6:
            y = min_y + margin
            while y <= max_y - margin + 1e-6:
                in_keepout = (
                    keepout_added
                    and (kx1 - 0.8 <= x <= kx2 + 0.8)
                    and (ky1 - 0.8 <= y <= ky2 + 0.8)
                )
                near_fp = any(
                    math.hypot(x - fp["x_mm"], y - fp["y_mm"]) < 3.0
                    for fp in footprints
                )
                if not in_keepout and not near_fp:
                    via_uuid = str(uuid.uuid4())
                    additions.append(
                        f'\t(via (at {x:.3f} {y:.3f}) (size {via_diameter_mm:.3f}) '
                        f'(drill {via_drill_mm:.3f}) (layers "F.Cu" "B.Cu") '
                        f'(net {net_id}) (uuid "{via_uuid}"))'
                    )
                    vias_added += 1
                y += computed_pitch
            x += computed_pitch

    closing_idx = pcb_text.rfind(")")
    if closing_idx < 0:
        raise ValueError(f"Malformed KiCad PCB file (missing closing paren): {board_file}")
    updated_pcb = pcb_text[:closing_idx] + "\n" + "\n".join(additions) + "\n)\n"
    board_file.write_text(updated_pcb, encoding="utf-8")

    return {
        "board_file": str(board_file),
        "net_name": net_name,
        "net_id": net_id,
        "layers_poured": target_layers,
        "zone_bounds_mm": [zx1, zy1, zx2, zy2],
        "keepout_added": keepout_added,
        "via_stitching_pitch_mm": computed_pitch,
        "vias_added": vias_added,
        "note": "Run refill_live_zones (or press 'B' in KiCad PCB Editor) and run_drc to verify copper pour clearances.",
    }


def _find_local_freerouting_jar() -> Path | None:
    env_jar = os.environ.get("FREEROUTING_JAR", "").strip()
    if env_jar:
        candidate = Path(env_jar).expanduser()
        if candidate.is_file():
            return candidate
    for folder in (
        Path.cwd() / "tools",
        Path.home() / "Downloads",
        Path.home() / ".local" / "bin",
    ):
        if folder.is_dir():
            matches = sorted(folder.glob("freerouting*.jar"))
            if matches:
                return matches[-1]
    return None


def run_local_autorouter(
    project_name: str,
    *,
    engine: str = "auto",
    max_passes: int = 20,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Run a local offline PCB autorouter (Freerouting JAR or KiCadRoutingTools).

    Never contacts external services. If no local router binary is installed,
    returns an honest diagnostic with offline installation instructions.
    """
    proj_dir = project_path(project_name)
    board_file = proj_dir / f"{proj_dir.name}.kicad_pcb"
    if not board_file.is_file():
        raise FileNotFoundError(f"PCB file does not exist: {board_file}")

    normalized_engine = engine.strip().lower()
    if normalized_engine not in {"auto", "freerouting", "krt"}:
        raise ValueError("engine must be 'auto', 'freerouting', or 'krt'.")

    java_bin = shutil.which("java")
    freerouting_jar = _find_local_freerouting_jar()
    krt_bin = shutil.which("krt") or shutil.which("kicad-routing-tools")

    if normalized_engine in {"auto", "freerouting"} and freerouting_jar and java_bin:
        dsn_file = proj_dir / f"{proj_dir.name}.dsn"
        ses_file = proj_dir / f"{proj_dir.name}.ses"
        if not dsn_file.is_file():
            return {
                "ok": False,
                "engine": "freerouting",
                "installed": True,
                "freerouting_jar": str(freerouting_jar),
                "board_file": str(board_file),
                "error": (
                    f"Specctra DSN file not found at {dsn_file}. "
                    "Export File -> Export -> Specctra DSN in KiCad PCB Editor first."
                ),
            }
        completed = subprocess.run(
            [
                java_bin,
                "-jar",
                str(freerouting_jar),
                "-de",
                str(dsn_file),
                "-do",
                str(ses_file),
                "-mp",
                str(max(1, int(max_passes))),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "ok": completed.returncode == 0 and ses_file.is_file(),
            "engine": "freerouting",
            "installed": True,
            "freerouting_jar": str(freerouting_jar),
            "dsn_file": str(dsn_file),
            "ses_file": str(ses_file),
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-500:],
            "stderr_tail": completed.stderr[-500:],
            "next_step": "Import the generated .ses file in KiCad PCB Editor (File -> Import -> Specctra Session) and run_drc.",
        }

    if normalized_engine in {"auto", "krt"} and krt_bin:
        completed = subprocess.run(
            [krt_bin, str(board_file)],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "ok": completed.returncode == 0,
            "engine": "krt",
            "installed": True,
            "executable": krt_bin,
            "board_file": str(board_file),
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-500:],
            "stderr_tail": completed.stderr[-500:],
        }

    return {
        "ok": False,
        "installed": False,
        "engine_requested": normalized_engine,
        "board_file": str(board_file),
        "detected": {
            "java": bool(java_bin),
            "freerouting_jar": str(freerouting_jar) if freerouting_jar else None,
            "krt": krt_bin,
        },
        "install_instructions": (
            "Install a local offline autorouter: "
            "(1) Place freerouting-2.x.jar in ./tools/ (or set FREEROUTING_JAR) with Java 17+, OR "
            "(2) Install KiCadRoutingTools (drandyhaas/KiCadRoutingTools) onto PATH."
        ),
    }
