from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
from typing import Any

from pydantic import BaseModel, Field

from .core import project_path


class DesignIR(BaseModel):
    """Typed Intermediate Representation for deterministic KiCad schematic/PCB compilation."""

    project_name: str = Field(..., min_length=1)
    requirements: list[str] = Field(default_factory=list)
    sheets: list[str] = Field(default_factory=lambda: ["00_Top_Architecture.kicad_sch"])
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    components: list[dict[str, Any]] = Field(default_factory=list)
    nets: list[dict[str, Any]] = Field(default_factory=list)
    power_domains: list[dict[str, Any]] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)


def export_design_evidence_package(
    project_name: str,
    *,
    erc_result: dict[str, Any] | None = None,
    drc_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Export EVIDENCE_MANIFEST.json (SHA-256 digests + logs) and HUMAN_SIGNOFF_CHECKLIST.md."""
    proj_dir = project_path(project_name)
    if not proj_dir.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {proj_dir}")

    out_dir = proj_dir / "evidence_package"
    out_dir.mkdir(parents=True, exist_ok=True)

    file_hashes: dict[str, str] = {}
    for item in sorted(proj_dir.iterdir()):
        if item.is_file() and item.suffix.lower() in {
            ".kicad_pro",
            ".kicad_sch",
            ".kicad_pcb",
            ".kicad_dru",
            ".csv",
        }:
            file_hashes[item.name] = hashlib.sha256(item.read_bytes()).hexdigest()

    manifest = {
        "project_name": proj_dir.name,
        "generated_at_unix": int(time.time()),
        "files_sha256": file_hashes,
        "erc_summary": {
            "passed": bool(erc_result.get("success")) if isinstance(erc_result, dict) else None,
        },
        "drc_summary": {
            "passed": bool(drc_result.get("success")) if isinstance(drc_result, dict) else None,
        },
        "disclaimer": (
            "Automated ERC, DRC, SPICE, and AI checks are engineering verification aids only. "
            "They do NOT constitute FCC, CE, WPC/BIS, UL, or fabrication sign-off."
        ),
    }

    manifest_path = out_dir / "EVIDENCE_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    checklist_md = (
        f"# Human Engineering Sign-Off Checklist — `{proj_dir.name}`\n\n"
        "> **IMPORTANT:** Automated ERC, DRC, SPICE, and AI checks do **not** replace human "
        "engineering review or accredited regulatory lab certification.\n\n"
        "## Mandatory Manual Sign-Off Items\n"
        "- [ ] Confirm every IC pinout, polarity, and footprint land pattern against official vendor datasheets.\n"
        "- [ ] Verify 100% copper routing (`unconnected == 0`) and refilled GND/Power copper zones.\n"
        "- [ ] Verify thermal dissipation, copper weight, heatsinking, and Li-ion BMS/NTC/fusing safety.\n"
        "- [ ] Confirm enclosure mechanical fit, connector keepouts, and M3 mounting hole clearances.\n"
        "- [ ] Verify fabricator DFM rules (`.kicad_dru`), impedance stackup coupon, and Gerber/Drill/CPL files.\n"
        "- [ ] Complete required regulatory EMC/RF/safety testing (FCC / CE / WPC & BIS / RoHS / UL).\n"
    )
    checklist_path = out_dir / "HUMAN_SIGNOFF_CHECKLIST.md"
    checklist_path.write_text(checklist_md, encoding="utf-8")

    return {
        "ok": True,
        "evidence_dir": str(out_dir),
        "manifest_file": str(manifest_path),
        "checklist_file": str(checklist_path),
        "hashed_file_count": len(file_hashes),
    }
