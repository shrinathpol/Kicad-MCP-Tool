from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from pypdf import PdfReader

from .core import project_path

# IPC-7351B fillet goals (J_T toe, J_H heel, J_S side) in mm by density level
_IPC7351_FILLETS: dict[str, dict[str, tuple[float, float, float]]] = {
    # (J_T, J_H, J_S)
    "QFN": {"A": (0.40, 0.00, 0.05), "B": (0.30, 0.00, 0.00), "C": (0.20, 0.00, -0.04)},
    "LQFP": {"A": (0.55, 0.45, 0.05), "B": (0.35, 0.35, 0.03), "C": (0.15, 0.25, 0.01)},
    "SOIC": {"A": (0.55, 0.45, 0.05), "B": (0.35, 0.35, 0.03), "C": (0.15, 0.25, 0.01)},
    "CHIP": {"A": (0.55, 0.00, 0.05), "B": (0.35, 0.00, 0.00), "C": (0.15, 0.00, -0.05)},
    "DIP": {"A": (0.00, 0.00, 0.00), "B": (0.00, 0.00, 0.00), "C": (0.00, 0.00, 0.00)},
}

_VALID_ERC_TYPES: frozenset[str] = frozenset(
    {
        "input",
        "output",
        "bidirectional",
        "tri_state",
        "passive",
        "free",
        "unspecified",
        "power_in",
        "power_out",
        "open_collector",
        "open_emitter",
        "no_connect",
    }
)


def infer_pin_electrical_type(pin_name: str) -> str:
    """Deterministically infer KiCad ERC pin electrical type from pin name."""
    name = pin_name.strip().upper()
    if re.fullmatch(r"(NC|DNC|N\.C\.|NO_CONNECT|UNUSED\d*)", name):
        return "no_connect"
    if re.search(r"(^|_)(GND|VSS|AGND|DGND|PGND|EP|THERMAL|PAD)(\d*|$)", name):
        return "power_in"
    if re.search(r"(^|_)(VOUT|LDO_OUT|REG_OUT|SW_OUT)(\d*|$)", name):
        return "power_out"
    if re.search(r"(^|_)(VDD|VCC|VBAT|VBUS|VIN|AVDD|DVDD|IOVDD|PVDD|VSYS|3V3|5V)(\d*|$)", name):
        return "power_in"
    if re.search(r"(^|_)(SDA|SWDIO|GPIO\d*|IO\d+|DQ\d+|D\+|D-|DP|DM|CANH|CANL|I2C)", name):
        return "bidirectional"
    if re.search(r"(^|_)(TXD?|MISO|DOUT|SDO|OUT\d*|PWM\d*|INT\d*|IRQ|NINT|STAT)", name):
        return "output"
    if re.search(r"(^|_)(RXD?|MOSI|DIN|SDI|IN\d*|CLK|SCK|SCLK|SCL|CSN?|SS|EN|RST|NRST|RESET|BOOT\d*|SWCLK)", name):
        return "input"
    return "passive"


class PinSpec(BaseModel):
    number: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    electrical_type: str | None = None

    @model_validator(mode="after")
    def _normalize_pin(self) -> "PinSpec":
        self.number = self.number.strip()
        self.name = self.name.strip()
        if not self.electrical_type:
            self.electrical_type = infer_pin_electrical_type(self.name)
        else:
            et = self.electrical_type.strip().lower()
            if et not in _VALID_ERC_TYPES:
                raise ValueError(
                    f"Invalid electrical_type '{self.electrical_type}' for pin {self.number}."
                )
            self.electrical_type = et
        return self


class PackageDimSpec(BaseModel):
    part_name: str = Field(..., min_length=1)
    package_family: Literal["QFN", "LQFP", "SOIC", "CHIP", "DIP"] = "QFN"
    view_orientation: Literal["TOP_VIEW", "BOTTOM_VIEW"] = "TOP_VIEW"
    pin_count: int = Field(..., ge=2, le=256)
    body_x_mm: float = Field(..., gt=0.2, le=100.0)
    body_y_mm: float = Field(..., gt=0.2, le=100.0)
    body_height_mm: float = Field(1.0, gt=0.1, le=50.0)
    pitch_mm: float = Field(..., gt=0.2, le=10.0)
    lead_width_mm: float = Field(..., gt=0.08, le=5.0)
    lead_length_mm: float = Field(..., gt=0.1, le=5.0)
    ep_x_mm: float = Field(0.0, ge=0.0, le=80.0)
    ep_y_mm: float = Field(0.0, ge=0.0, le=80.0)
    density_level: Literal["A", "B", "C"] = "B"
    add_thermal_vias: bool = False
    step_model_path: str = ""

    @model_validator(mode="after")
    def _validate_geometry(self) -> "PackageDimSpec":
        if self.package_family in {"QFN", "LQFP"} and self.pin_count % 4 != 0:
            raise ValueError(f"{self.package_family} pin_count must be divisible by 4.")
        if self.package_family in {"SOIC", "DIP"} and self.pin_count % 2 != 0:
            raise ValueError(f"{self.package_family} pin_count must be even.")
        if self.package_family == "CHIP" and self.pin_count != 2:
            raise ValueError("CHIP package_family must have pin_count == 2.")
        if self.package_family != "CHIP" and self.lead_width_mm >= self.pitch_mm:
            raise ValueError(
                f"lead_width_mm ({self.lead_width_mm}) must be smaller than pitch_mm ({self.pitch_mm})."
            )
        if self.ep_x_mm > 0 and self.ep_x_mm >= self.body_x_mm:
            raise ValueError("ep_x_mm must be smaller than body_x_mm.")
        if self.ep_y_mm > 0 and self.ep_y_mm >= self.body_y_mm:
            raise ValueError("ep_y_mm must be smaller than body_y_mm.")
        return self


def validate_pinout_invariants(
    pins: list[PinSpec],
    expected_pin_count: int,
    has_exposed_pad: bool = False,
) -> list[PinSpec]:
    """Enforce zero missing/duplicate pins before generating any symbol or footprint."""
    seen: set[str] = set()
    numeric_pins: set[int] = set()
    ep_pins: list[str] = []

    for pin in pins:
        num = pin.number.upper()
        if num in seen:
            raise ValueError(f"Duplicate pin number detected: '{pin.number}'.")
        seen.add(num)
        if num.isdigit():
            numeric_pins.add(int(num))
        elif num in {"EP", "PAD", "THERMAL"}:
            ep_pins.append(num)
        else:
            raise ValueError(f"Unsupported non-numeric pin designator '{pin.number}'.")

    expected_set = set(range(1, expected_pin_count + 1))
    missing = sorted(expected_set - numeric_pins)
    if missing:
        raise ValueError(f"Missing pin numbers from 1..{expected_pin_count}: {missing[:10]}.")

    extra = sorted(numeric_pins - expected_set)
    if extra:
        if has_exposed_pad and extra == [expected_pin_count + 1] and not ep_pins:
            pass
        else:
            raise ValueError(f"Unexpected extra pin numbers beyond {expected_pin_count}: {extra}.")
    return pins


def extract_datasheet_part_spec(pdf_path: str, max_pages: int = 40) -> dict[str, Any]:
    """Extract pin table candidates and mechanical drawing page indices from a local PDF datasheet."""
    path = Path(pdf_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Datasheet PDF not found: {path}")

    reader = PdfReader(str(path))
    total_pages = len(reader.pages)
    scan_pages = min(total_pages, max(1, int(max_pages)))

    pin_candidates: list[dict[str, str]] = []
    seen_nums: set[str] = set()
    mechanical_pages: list[int] = []
    pin_pages: list[int] = []

    pin_line_re = re.compile(r"^\s*(\d{1,3})\s+([A-Za-z][A-Za-z0-9_/+.-]{1,24})\b")
    mech_keywords = ("package outline", "recommended land pattern", "mechanical data", "package dimensions")
    pin_keywords = ("pin configuration", "pin functions", "pin description", "pin assignment")

    for idx in range(scan_pages):
        text = reader.pages[idx].extract_text() or ""
        lowered = text.lower()
        if any(k in lowered for k in mech_keywords):
            mechanical_pages.append(idx + 1)
        if any(k in lowered for k in pin_keywords):
            pin_pages.append(idx + 1)
            for raw_line in text.splitlines():
                m = pin_line_re.match(raw_line)
                if m:
                    num, pname = m.group(1), m.group(2)
                    if num not in seen_nums and int(num) <= 256:
                        seen_nums.add(num)
                        pin_candidates.append(
                            {
                                "number": num,
                                "name": pname,
                                "electrical_type": infer_pin_electrical_type(pname),
                            }
                        )

    return {
        "pdf_path": str(path),
        "total_pages": total_pages,
        "scanned_pages": scan_pages,
        "pin_table_pages": pin_pages,
        "mechanical_drawing_pages": mechanical_pages,
        "extracted_pin_count": len(pin_candidates),
        "pin_candidates": pin_candidates,
        "note": (
            "Verify every extracted pin and mechanical dimension against the official datasheet "
            "before calling generate_custom_symbol or generate_ipc7351_footprint."
        ),
    }


def _snap_100mil(val_mm: float) -> float:
    return round(round(val_mm / 2.54) * 2.54, 2)


def generate_kicad_symbol(
    project_name: str,
    part_name: str,
    pins: list[dict[str, Any]],
    *,
    reference_prefix: str = "U",
    footprint_id: str = "",
    datasheet: str = "",
    description: str = "",
    expected_pin_count: int | None = None,
    has_exposed_pad: bool = False,
) -> dict[str, Any]:
    """Generate a KLC-compliant, 100-mil-grid KiCad 10 `.kicad_sym` symbol library."""
    parsed_pins = [PinSpec(**p) for p in pins]
    if expected_pin_count is not None:
        validate_pinout_invariants(parsed_pins, expected_pin_count, has_exposed_pad=has_exposed_pad)
    else:
        # Still check for duplicate pin numbers
        seen: set[str] = set()
        for p in parsed_pins:
            if p.number.upper() in seen:
                raise ValueError(f"Duplicate pin number: {p.number}")
            seen.add(p.number.upper())

    top_pins: list[PinSpec] = []
    bottom_pins: list[PinSpec] = []
    left_pins: list[PinSpec] = []
    right_pins: list[PinSpec] = []

    for pin in parsed_pins:
        et = pin.electrical_type or "passive"
        upper = pin.name.upper()
        if et == "power_in" and re.search(r"(GND|VSS|EP|THERMAL)", upper):
            bottom_pins.append(pin)
        elif et in {"power_in", "power_out"}:
            top_pins.append(pin)
        elif et in {"input", "no_connect"}:
            left_pins.append(pin)
        else:
            right_pins.append(pin)

    pin_len = 2.54
    side_rows = max(len(left_pins), len(right_pins), 2)
    tb_cols = max(len(top_pins), len(bottom_pins), 2)
    half_w = _snap_100mil(max(7.62, (tb_cols + 1) * 2.54 / 2.0 + 2.54))
    half_h = _snap_100mil(max(7.62, (side_rows + 1) * 2.54 / 2.0 + 2.54))

    pin_lines: list[str] = []

    def _emit_pin(pin: PinSpec, x: float, y: float, angle: int) -> None:
        et = pin.electrical_type or "passive"
        pin_lines.append(
            f'\t\t\t(pin {et} line (at {x:.2f} {y:.2f} {angle}) (length {pin_len:.2f})\n'
            f'\t\t\t\t(name "{pin.name}" (effects (font (size 1.27 1.27))))\n'
            f'\t\t\t\t(number "{pin.number}" (effects (font (size 1.27 1.27))))\n'
            f'\t\t\t)'
        )

    for idx, pin in enumerate(left_pins):
        y = _snap_100mil(half_h - 2.54 * (idx + 1))
        _emit_pin(pin, -half_w - pin_len, y, 0)

    for idx, pin in enumerate(right_pins):
        y = _snap_100mil(half_h - 2.54 * (idx + 1))
        _emit_pin(pin, half_w + pin_len, y, 180)

    for idx, pin in enumerate(top_pins):
        x = _snap_100mil(-half_w + 2.54 * (idx + 1))
        _emit_pin(pin, x, half_h + pin_len, 270)

    for idx, pin in enumerate(bottom_pins):
        x = _snap_100mil(-half_w + 2.54 * (idx + 1))
        _emit_pin(pin, x, -half_h - pin_len, 90)

    safe_part = re.sub(r"[^A-Za-z0-9_.-]+", "_", part_name.strip())
    sym_content = (
        '(kicad_symbol_lib\n'
        '\t(version 20241209)\n'
        '\t(generator "kicad_mcp_library_engine")\n'
        '\t(generator_version "10.0")\n'
        f'\t(symbol "{safe_part}"\n'
        '\t\t(exclude_from_sim no)\n'
        '\t\t(in_bom yes)\n'
        '\t\t(on_board yes)\n'
        f'\t\t(property "Reference" "{reference_prefix}" (at {-half_w:.2f} {half_h + 5.08:.2f} 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
        f'\t\t(property "Value" "{safe_part}" (at {half_w:.2f} {half_h + 5.08:.2f} 0) (effects (font (size 1.27 1.27)) (justify right)))\n'
        f'\t\t(property "Footprint" "{footprint_id}" (at 0 {-half_h - 5.08:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        f'\t\t(property "Datasheet" "{datasheet}" (at 0 {-half_h - 7.62:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        f'\t\t(property "Description" "{description}" (at 0 {-half_h - 10.16:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        f'\t\t(symbol "{safe_part}_0_1"\n'
        f'\t\t\t(rectangle (start {-half_w:.2f} {half_h:.2f}) (end {half_w:.2f} {-half_h:.2f})\n'
        '\t\t\t\t(stroke (width 0.254) (type default))\n'
        '\t\t\t\t(fill (type background))\n'
        '\t\t\t)\n'
        '\t\t)\n'
        f'\t\t(symbol "{safe_part}_1_1"\n'
        + "\n".join(pin_lines)
        + "\n\t\t)\n\t)\n)\n"
    )

    proj_dir = project_path(project_name)
    lib_dir = proj_dir / "libraries"
    lib_dir.mkdir(parents=True, exist_ok=True)
    sym_file = lib_dir / f"{safe_part}.kicad_sym"
    sym_file.write_text(sym_content, encoding="utf-8")

    klc = validate_generated_symbol(sym_file)
    return {
        "symbol_file": str(sym_file),
        "symbol_name": safe_part,
        "pin_count": len(parsed_pins),
        "grid_mm": 2.54,
        "klc_check": klc,
    }


def _round_grid(val: float, step: float = 0.01) -> float:
    return round(round(val / step) * step, 4)


def generate_ipc7351_footprint(
    project_name: str,
    spec_dict: dict[str, Any],
) -> dict[str, Any]:
    """Generate a top-view IPC-7351B KiCad 10 `.kicad_mod` footprint with windowpane EP paste & KLC checks."""
    spec = PackageDimSpec(**spec_dict)
    jt, jh, js = _IPC7351_FILLETS[spec.package_family][spec.density_level]
    mirror_x = -1.0 if spec.view_orientation == "BOTTOM_VIEW" else 1.0

    pad_w = _round_grid(spec.lead_width_mm + 2.0 * js)
    pad_l = _round_grid(spec.lead_length_mm + jt + jh)
    pad_lines: list[str] = []
    pad_coords: list[tuple[float, float, float, float]] = []

    def _emit_smd_pad(num: str, x: float, y: float, w: float, h: float) -> None:
        mx = _round_grid(x * mirror_x)
        my = _round_grid(y)
        pad_coords.append((mx, my, w, h))
        pad_lines.append(
            f'\t(pad "{num}" smd roundrect (at {mx:.4f} {my:.4f}) (size {w:.4f} {h:.4f}) '
            f'(layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25))'
        )

    if spec.package_family in {"QFN", "LQFP"}:
        per_side = spec.pin_count // 4
        span = (per_side - 1) * spec.pitch_mm
        dist_x = spec.body_x_mm / 2.0 + (jt - jh) / 2.0
        dist_y = spec.body_y_mm / 2.0 + (jt - jh) / 2.0
        pin_num = 1
        # Left side (top to bottom)
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), -dist_x, -span / 2.0 + i * spec.pitch_mm, pad_l, pad_w)
            pin_num += 1
        # Bottom side (left to right)
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), -span / 2.0 + i * spec.pitch_mm, dist_y, pad_w, pad_l)
            pin_num += 1
        # Right side (bottom to top)
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), dist_x, span / 2.0 - i * spec.pitch_mm, pad_l, pad_w)
            pin_num += 1
        # Top side (right to left)
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), span / 2.0 - i * spec.pitch_mm, -dist_y, pad_w, pad_l)
            pin_num += 1

    elif spec.package_family == "SOIC":
        per_side = spec.pin_count // 2
        span = (per_side - 1) * spec.pitch_mm
        dist_x = spec.body_x_mm / 2.0 + (jt - jh) / 2.0
        pin_num = 1
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), -dist_x, -span / 2.0 + i * spec.pitch_mm, pad_l, pad_w)
            pin_num += 1
        for i in range(per_side):
            _emit_smd_pad(str(pin_num), dist_x, span / 2.0 - i * spec.pitch_mm, pad_l, pad_w)
            pin_num += 1

    elif spec.package_family == "CHIP":
        dist_x = max(spec.body_x_mm / 2.0 - spec.lead_length_mm / 2.0 + jt / 2.0, pad_l * 0.65)
        _emit_smd_pad("1", -dist_x, 0.0, pad_l, pad_w)
        _emit_smd_pad("2", dist_x, 0.0, pad_l, pad_w)

    elif spec.package_family == "DIP":
        per_side = spec.pin_count // 2
        drill = _round_grid(spec.lead_width_mm + 0.25)
        pad_d = _round_grid(drill + 0.65)
        # Pin 1 origin for THT per IPC-7351B / KLC
        for i in range(per_side):
            y = _round_grid(i * spec.pitch_mm)
            shape = "rect" if i == 0 else "oval"
            pad_coords.append((0.0, y, pad_d, pad_d))
            pad_lines.append(
                f'\t(pad "{i + 1}" thru_hole {shape} (at 0.0000 {y:.4f}) '
                f'(size {pad_d:.4f} {pad_d:.4f}) (drill {drill:.4f}) (layers "*.Cu" "*.Mask"))'
            )
        for i in range(per_side):
            y = _round_grid((per_side - 1 - i) * spec.pitch_mm)
            x = _round_grid(spec.body_x_mm)
            pad_coords.append((x, y, pad_d, pad_d))
            pad_lines.append(
                f'\t(pad "{per_side + i + 1}" thru_hole oval (at {x:.4f} {y:.4f}) '
                f'(size {pad_d:.4f} {pad_d:.4f}) (drill {drill:.4f}) (layers "*.Cu" "*.Mask"))'
            )

    # Exposed Thermal Pad (EP) with 55-65% windowpane solder paste segmentation
    ep_paste_coverage_pct = None
    thermal_via_count = 0
    if spec.ep_x_mm > 0 and spec.ep_y_mm > 0 and spec.package_family != "DIP":
        ep_pin = str(spec.pin_count + 1)
        pad_lines.append(
            f'\t(pad "{ep_pin}" smd rect (at 0.0000 0.0000) '
            f'(size {spec.ep_x_mm:.4f} {spec.ep_y_mm:.4f}) (layers "F.Cu" "F.Mask"))'
        )
        # Choose 2x2 or 3x3 windowpane grid targeting ~60% paste coverage
        grid_n = 3 if min(spec.ep_x_mm, spec.ep_y_mm) >= 3.2 else 2
        target_linear = math.sqrt(0.60)
        cell_w = spec.ep_x_mm / grid_n
        cell_h = spec.ep_y_mm / grid_n
        pane_w = _round_grid(cell_w * target_linear)
        pane_h = _round_grid(cell_h * target_linear)
        total_paste_area = 0.0
        for ix in range(grid_n):
            for iy in range(grid_n):
                px = _round_grid(-spec.ep_x_mm / 2.0 + (ix + 0.5) * cell_w)
                py = _round_grid(-spec.ep_y_mm / 2.0 + (iy + 0.5) * cell_h)
                total_paste_area += pane_w * pane_h
                pad_lines.append(
                    f'\t(pad "" smd rect (at {px:.4f} {py:.4f}) '
                    f'(size {pane_w:.4f} {pane_h:.4f}) (layers "F.Paste"))'
                )
        ep_paste_coverage_pct = round(100.0 * total_paste_area / (spec.ep_x_mm * spec.ep_y_mm), 1)

        if spec.add_thermal_vias:
            # IPC-4761 Type VII 0.3 mm drill / 0.6 mm pad thermal via grid inside EP
            via_pitch = 1.0
            nx_v = max(1, int((spec.ep_x_mm - 0.6) // via_pitch) + 1)
            ny_v = max(1, int((spec.ep_y_mm - 0.6) // via_pitch) + 1)
            for ix in range(nx_v):
                for iy in range(ny_v):
                    vx = _round_grid((ix - (nx_v - 1) / 2.0) * via_pitch)
                    vy = _round_grid((iy - (ny_v - 1) / 2.0) * via_pitch)
                    pad_lines.append(
                        f'\t(pad "{ep_pin}" thru_hole circle (at {vx:.4f} {vy:.4f}) '
                        f'(size 0.6000 0.6000) (drill 0.3000) (layers "*.Cu"))'
                    )
                    thermal_via_count += 1

    # Compute courtyard bounds (0.25 mm excess rounded to 0.05 mm per IPC-7351B)
    xs_min = [x - w / 2.0 for x, _y, w, _h in pad_coords] + [-spec.body_x_mm / 2.0]
    xs_max = [x + w / 2.0 for x, _y, w, _h in pad_coords] + [spec.body_x_mm / 2.0]
    ys_min = [y - h / 2.0 for _x, y, _w, h in pad_coords] + [-spec.body_y_mm / 2.0]
    ys_max = [y + h / 2.0 for _x, y, _w, h in pad_coords] + [spec.body_y_mm / 2.0]

    crt_x1 = _round_grid(min(xs_min) - 0.25, 0.05)
    crt_x2 = _round_grid(max(xs_max) + 0.25, 0.05)
    crt_y1 = _round_grid(min(ys_min) - 0.25, 0.05)
    crt_y2 = _round_grid(max(ys_max) + 0.25, 0.05)

    bx = spec.body_x_mm / 2.0
    by = spec.body_y_mm / 2.0
    pin1_x, pin1_y = (pad_coords[0][0], pad_coords[0][1]) if pad_coords else (-bx, -by)
    dot_x = _round_grid(crt_x1 - 0.4)
    dot_y = _round_grid(pin1_y)

    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{spec.part_name}_{spec.package_family}-{spec.pin_count}")
    attr_type = "through_hole" if spec.package_family == "DIP" else "smd"

    model_block = ""
    if spec.step_model_path.strip():
        model_block = (
            f'\t(model "{spec.step_model_path.strip()}"\n'
            '\t\t(offset (xyz 0 0 0))\n'
            '\t\t(scale (xyz 1 1 1))\n'
            '\t\t(rotate (xyz 0 0 0))\n'
            '\t)\n'
        )

    fp_content = (
        f'(footprint "{safe_name}"\n'
        '\t(version 20241229)\n'
        '\t(generator "kicad_mcp_library_engine")\n'
        '\t(generator_version "10.0")\n'
        '\t(layer "F.Cu")\n'
        f'\t(descr "IPC-7351B {spec.package_family}-{spec.pin_count} Density {spec.density_level}, view={spec.view_orientation}")\n'
        f'\t(property "Reference" "REF**" (at 0 {crt_y1 - 1.0:.2f} 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t(property "Value" "{safe_name}" (at 0 {crt_y2 + 1.0:.2f} 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t(attr {attr_type})\n'
        f'\t(fp_rect (start {-bx:.4f} {-by:.4f}) (end {bx:.4f} {by:.4f}) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))\n'
        f'\t(fp_rect (start {crt_x1:.4f} {crt_y1:.4f}) (end {crt_x2:.4f} {crt_y2:.4f}) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))\n'
        f'\t(fp_circle (center {dot_x:.4f} {dot_y:.4f}) (end {dot_x + 0.2:.4f} {dot_y:.4f}) (stroke (width 0.15) (type solid)) (fill solid) (layer "F.SilkS"))\n'
        + "\n".join(pad_lines)
        + "\n"
        + model_block
        + ")\n"
    )

    proj_dir = project_path(project_name)
    pretty_dir = proj_dir / "libraries" / f"{proj_dir.name}.pretty"
    pretty_dir.mkdir(parents=True, exist_ok=True)
    mod_file = pretty_dir / f"{safe_name}.kicad_mod"
    mod_file.write_text(fp_content, encoding="utf-8")

    klc = validate_generated_footprint(mod_file, ep_paste_coverage_pct=ep_paste_coverage_pct)
    return {
        "footprint_file": str(mod_file),
        "footprint_name": safe_name,
        "package_family": spec.package_family,
        "density_level": spec.density_level,
        "mirrored_from_bottom_view": spec.view_orientation == "BOTTOM_VIEW",
        "pad_size_mm": [pad_l, pad_w],
        "courtyard_mm": [crt_x1, crt_y1, crt_x2, crt_y2],
        "ep_paste_coverage_percent": ep_paste_coverage_pct,
        "thermal_vias_added": thermal_via_count,
        "klc_check": klc,
    }


def validate_generated_symbol(sym_file: Path) -> dict[str, Any]:
    """Run built-in KiCad Library Convention (KLC) checks on a generated `.kicad_sym`."""
    text = sym_file.read_text(encoding="utf-8")
    issues: list[str] = []
    pin_re = re.compile(r'\(pin\s+(\w+)\s+\w+\s+\(at\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+\d+\)')
    num_re = re.compile(r'\(number\s+"([^"]+)"')
    pins_found = pin_re.findall(text)
    if not pins_found:
        issues.append("No pins found in symbol.")
    for et, xs, ys in pins_found:
        if et not in _VALID_ERC_TYPES:
            issues.append(f"Invalid ERC pin type: {et}")
        x, y = float(xs), float(ys)
        if abs(x / 2.54 - round(x / 2.54)) > 0.02 or abs(y / 2.54 - round(y / 2.54)) > 0.02:
            issues.append(f"Pin at ({x}, {y}) is off the 100-mil (2.54 mm) KLC grid.")
    nums = num_re.findall(text)
    if len(nums) != len(set(nums)):
        issues.append("Duplicate pin numbers found in symbol.")
    for prop in ("Reference", "Value", "Footprint"):
        if f'(property "{prop}"' not in text:
            issues.append(f"Missing required KLC property '{prop}'.")
    return {"passed": len(issues) == 0, "issue_count": len(issues), "issues": issues}


def validate_generated_footprint(
    mod_file: Path,
    *,
    ep_paste_coverage_pct: float | None = None,
) -> dict[str, Any]:
    """Run built-in KLC & IPC-7351B checks on a generated `.kicad_mod`."""
    text = mod_file.read_text(encoding="utf-8")
    issues: list[str] = []
    for required_layer in ('"F.CrtYd"', '"F.Fab"', '"F.SilkS"'):
        if required_layer not in text:
            issues.append(f"Missing required KLC layer {required_layer}.")
    if '(property "Reference"' not in text or '(property "Value"' not in text:
        issues.append("Missing Reference or Value property.")
    if ep_paste_coverage_pct is not None and not (50.0 <= ep_paste_coverage_pct <= 70.0):
        issues.append(
            f"Exposed pad paste coverage ({ep_paste_coverage_pct}%) outside 50-70% IPC target."
        )
    return {"passed": len(issues) == 0, "issue_count": len(issues), "issues": issues}
