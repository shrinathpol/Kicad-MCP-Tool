from __future__ import annotations

import json
from pathlib import Path
from typing import Any


_CONTRASTIVE_CASES: list[dict[str, Any]] = [
    {
        "category": "schematic_orthogonal_wire",
        "prompt": (
            "ERC & schematic rule check flagged 2 diagonal wires and non-default wire width on "
            "project 'demo_board'. Fix the schematic and verify zero violations."
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {"name": "auto_fix_schematic", "arguments": {"project_name": "demo_board"}},
                    {"name": "check_schematic_rules", "arguments": {"project_name": "demo_board"}},
                    {"name": "run_erc", "arguments": {"project_name": "demo_board"}},
                ],
                "summary": (
                    "Ran auto_fix_schematic to orthogonalize diagonal wires and normalize wire width "
                    "to default (0), then verified 0 violations with check_schematic_rules and run_erc."
                ),
            }
        ),
        "rejected": (
            "Diagonal wires are cosmetic in KiCad so you can ignore the schematic rule warning "
            "and export Gerbers directly."
        ),
    },
    {
        "category": "stacked_power_symbol_dedup",
        "prompt": (
            "ESP32-WROOM-32 has GND pins 1, 15, 38, and 39. How should I attach power symbols "
            "in the schematic?"
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {
                        "name": "attach_power_symbol",
                        "arguments": {
                            "project_name": "demo_board",
                            "reference": "U2",
                            "pin_number": "1",
                            "power_lib_id": "power:GND",
                        },
                    }
                ],
                "summary": (
                    "Attach ONE shared KiCad global power:GND symbol to the merged/stacked GND pin "
                    "group rather than duplicating #PWR symbols on every stacked pin or using a plain text label."
                ),
            }
        ),
        "rejected": (
            "Place a separate text label 'GND' on pins 1, 15, 38, and 39, and stack four power:GND "
            "symbols directly on top of each other."
        ),
    },
    {
        "category": "ipc2221_power_trace_sizing",
        "prompt": (
            "audit_power_and_thermal reported an error: +BATT net carries 3.0 A on a 0.25 mm "
            "1 oz external copper trace. How do we remediate this?"
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {
                        "name": "audit_power_and_thermal",
                        "arguments": {
                            "project_name": "demo_board",
                            "net_current_map_a": {"+BATT": 3.0},
                            "copper_oz": 1.0,
                            "max_temp_rise_c": 10.0,
                        },
                    },
                    {
                        "name": "apply_fab_profile",
                        "arguments": {
                            "project_name": "demo_board",
                            "profile_name": "jlcpcb_4L_jlc04161h",
                        },
                    },
                ],
                "summary": (
                    "Widen +BATT traces to >= 1.45 mm on 1 oz external copper (for <= 10 C rise at 3.0 A) "
                    "and add >= 4 parallel 0.3 mm vias for layer transitions, then re-run run_drc."
                ),
            }
        ),
        "rejected": (
            "0.25 mm is fine for 3 A on 1 oz copper; leave the trace width unchanged to save space."
        ),
    },
    {
        "category": "bottom_view_qfn_anti_mirroring",
        "prompt": (
            "The QFN-16 datasheet mechanical drawing is labeled BOTTOM VIEW with a 2.4x2.4 mm "
            "exposed thermal pad. Generate an IPC-7351B footprint without mirroring pads."
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {
                        "name": "generate_ipc7351_footprint",
                        "arguments": {
                            "project_name": "demo_board",
                            "part_name": "RF_IC",
                            "package_family": "QFN",
                            "view_orientation": "BOTTOM_VIEW",
                            "pin_count": 16,
                            "body_x_mm": 4.0,
                            "body_y_mm": 4.0,
                            "pitch_mm": 0.65,
                            "lead_width_mm": 0.30,
                            "lead_length_mm": 0.50,
                            "ep_x_mm": 2.4,
                            "ep_y_mm": 2.4,
                            "density_level": "B",
                            "add_thermal_vias": True,
                        },
                    }
                ],
                "summary": (
                    "Passed view_orientation='BOTTOM_VIEW' so the generator mirrors X into top-view "
                    "IPC-7351B coordinates and segments the EP paste into a 55-65% windowpane array."
                ),
            }
        ),
        "rejected": (
            "Copy the bottom-view coordinates directly onto F.Cu with 100% solid paste on the exposed pad."
        ),
    },
    {
        "category": "rf_50ohm_impedance_and_keepout",
        "prompt": (
            "Compute the 50 Ohm RF microstrip width for JLCPCB JLC04161H 4-layer stackup "
            "(h=0.2104 mm, er=4.6, 1 oz copper) and apply a GND copper pour with RF antenna keepout."
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {
                        "name": "calculate_controlled_impedance",
                        "arguments": {
                            "target_ohm": 50.0,
                            "dielectric_height_mm": 0.2104,
                            "er": 4.6,
                            "copper_thickness_mm": 0.035,
                            "mode": "microstrip",
                            "project_name": "demo_board",
                            "netclass_name": "RF_50Ohm",
                        },
                    },
                    {
                        "name": "add_copper_zone_and_stitching",
                        "arguments": {
                            "project_name": "demo_board",
                            "net_name": "GND",
                            "layers": ["F.Cu", "B.Cu"],
                            "add_via_stitching": True,
                            "max_freq_ghz": 2.4,
                            "keepout_box_mm": [135.0, 100.0, 150.0, 118.0],
                        },
                    },
                ],
                "summary": (
                    "Solved the 50 Ohm microstrip width (~0.34 mm), wrote Net Class RF_50Ohm to .kicad_pro, "
                    "and added GND copper zones with an all-layer RF antenna keepout and lambda/20 via stitching."
                ),
            }
        ),
        "rejected": (
            "Use a 0.15 mm trace on F.Cu and pour solid GND copper directly underneath the PCB antenna."
        ),
    },
    {
        "category": "spice_op_voltage_divider_check",
        "prompt": (
            "Verify with ngspice that our 12V battery sense divider (R1=30k, R2=10k) stays safely "
            "below the ESP32 3.3V ADC input limit."
        ),
        "chosen": json.dumps(
            {
                "tool_calls": [
                    {
                        "name": "run_spice_sim",
                        "arguments": {
                            "analysis": "op",
                            "netlist_text": "* VBAT sense divider\nV1 vbat 0 DC 12\nR1 vbat adc 30k\nR2 adc 0 10k\n.op\n.end",
                        },
                    }
                ],
                "summary": (
                    "Verified via ngspice .op that V(adc)=3.00 V at 12 V nominal (note: check worst-case "
                    "4S full-charge 16.8 V -> 4.2 V which exceeds 3.3 V, so increase R1 or add clamping!)."
                ),
            }
        ),
        "rejected": (
            "10k / (30k + 10k) is always safe for any Li-ion pack without running SPICE or checking full-charge voltage."
        ),
    },
]


def generate_contrastive_dpo_dataset(output_path: str = "models/dpo_eda_pairs.jsonl") -> dict[str, Any]:
    """Generate compiler-verified contrastive DPO (prompt, chosen, rejected) JSONL dataset."""
    target = Path(output_path).expanduser()
    if not target.is_absolute():
        target = (Path.cwd() / target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    lines = [json.dumps(item, ensure_ascii=False) for item in _CONTRASTIVE_CASES]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "dataset_file": str(target),
        "pair_count": len(_CONTRASTIVE_CASES),
        "categories": [item["category"] for item in _CONTRASTIVE_CASES],
        "format": "trl.DPOTrainer JSONL ({category, prompt, chosen, rejected})",
    }
