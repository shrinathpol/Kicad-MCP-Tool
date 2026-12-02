from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

PhaseName = Literal["architect", "schematic", "layout", "verify", "repair", "export"]
PhaseMode = Literal["auto", "architect", "schematic", "layout", "verify", "repair", "export", "all"]

VALID_PHASE_MODES: tuple[str, ...] = (
    "auto",
    "architect",
    "schematic",
    "layout",
    "verify",
    "repair",
    "export",
    "all",
)


@dataclass(frozen=True)
class AgentPhaseSpec:
    """Configuration for a single tool-filtered EDA agent phase."""

    name: PhaseName
    label: str
    tools: frozenset[str]
    instructions: str


PHASE_SPECS: dict[PhaseName, AgentPhaseSpec] = {
    "architect": AgentPhaseSpec(
        name="architect",
        label="Architect",
        tools=frozenset(
            {
                "get_kicad_status",
                "get_kicad_ipc_status",
                "calculate_ohms_law",
                "calculate_voltage_divider",
                "calculate_led_series_resistor",
                "calculate_rc_lowpass",
                "search_project_documents",
                "search_kicad_docs",
                "list_fab_profiles",
                "lookup_offline_part",
                "review_compliance",
                "create_project",
            }
        ),
        instructions=(
            "ACTIVE PHASE: ARCHITECT & REQUIREMENTS.\n"
            "Focus on the 6-point Pre-Design Checklist (power/BMS/switch, MCU/coding interface, "
            "main functional stage, user I/O, protection/stability, mechanical/DRC/compliance). "
            "Use deterministic calculators for resistor, divider, LED, and RC sizing, search local "
            "datasheets/docs before assuming ratings, and confirm missing user choices before "
            "creating files. Never claim certification or 100% accuracy."
        ),
    ),
    "schematic": AgentPhaseSpec(
        name="schematic",
        label="Schematic & ERC",
        tools=frozenset(
            {
                "create_project",
                "search_symbols",
                "extract_datasheet_part_spec",
                "generate_custom_symbol",
                "add_component",
                "connect_component_pins",
                "attach_power_symbol",
                "mark_pin_no_connect",
                "label_component_pin",
                "add_net_label",
                "create_hierarchical_sheet",
                "export_spice_netlist",
                "run_spice_sim",
                "check_schematic_rules",
                "auto_fix_schematic",
                "run_erc",
            }
        ),
        instructions=(
            "ACTIVE PHASE: SCHEMATIC & ERC.\n"
            "Verify every symbol in installed KiCad libraries before placing. Snap to the 100 mil "
            "(2.54 mm) grid, draw only 90-degree orthogonal default-width wires (stroke_width=0), "
            "attach ONE shared KiCad global power symbol per stacked/adjacent same-rail pin group "
            "(never duplicate power symbols or plain text rails), keep passive text horizontal and "
            "outside bodies, and use 180-degree leftward stubs for left-facing labels. Size SMD "
            "packages for voltage/power (0603/0805/1206/SMB/1812). Finish with check_schematic_rules, "
            "auto_fix_schematic, and run_erc until zero violations remain."
        ),
    ),
    "layout": AgentPhaseSpec(
        name="layout",
        label="PCB Layout & DRC",
        tools=frozenset(
            {
                "get_kicad_status",
                "get_kicad_ipc_status",
                "get_live_selection",
                "get_live_board_summary",
                "search_footprints",
                "generate_ipc7351_footprint",
                "list_fab_profiles",
                "apply_fab_profile",
                "set_board_constraints",
                "auto_size_board_outline",
                "place_footprint",
                "move_footprint_live",
                "calculate_controlled_impedance",
                "optimize_placement",
                "add_copper_zone_and_stitching",
                "refill_live_zones",
                "run_local_autorouter",
                "run_drc",
            }
        ),
        instructions=(
            "ACTIVE PHASE: PCB LAYOUT & DRC.\n"
            "Verify top-view IPC-7351B footprints in installed libraries before placing. Set explicit "
            "fabricator DRC constraints first, lock connectors/mounting holes/RF antenna edge keepouts, "
            "cluster decoupling caps within 2-3 mm of IC pins, separate switching power stages from "
            "analog/RF stages, size the board outline with margin, and run run_drc after edits. "
            "Never claim automatic copper routing unless an explicit routing tool succeeded."
        ),
    ),
    "verify": AgentPhaseSpec(
        name="verify",
        label="Verify & Sim",
        tools=frozenset(
            {
                "get_kicad_status",
                "check_schematic_rules",
                "run_erc",
                "run_drc",
                "export_spice_netlist",
                "run_spice_sim",
                "audit_power_and_thermal",
                "inspect_visual_layout",
                "review_compliance",
            }
        ),
        instructions=(
            "ACTIVE PHASE: VERIFY, SPICE SIM & THERMAL AUDIT.\n"
            "Run check_schematic_rules, run_erc, run_drc, run_spice_sim, audit_power_and_thermal, "
            "and inspect_visual_layout. Proactively flag High/Medium/Low electrical, thermal, EMI/RF, "
            "and Li-ion safety gaps. Never claim ERC/DRC/SPICE constitutes regulatory certification."
        ),
    ),
    "repair": AgentPhaseSpec(
        name="repair",
        label="Repair & Rollback",
        tools=frozenset(
            {
                "auto_fix_schematic",
                "check_schematic_rules",
                "run_erc",
                "run_drc",
                "create_checkpoint",
                "rollback_checkpoint",
                "get_session_diff",
            }
        ),
        instructions=(
            "ACTIVE PHASE: REPAIR & SAFE ROLLBACK.\n"
            "Create a checkpoint before risky repairs, run auto_fix_schematic, verify with "
            "check_schematic_rules and run_erc/run_drc (max 3 repair attempts before escalating to human), "
            "and use rollback_checkpoint if a repair regresses the design."
        ),
    ),
    "export": AgentPhaseSpec(
        name="export",
        label="BOM & Export",
        tools=frozenset(
            {
                "lookup_offline_part",
                "lookup_live_bom_stock",
                "export_bom",
                "export_manufacturing_files",
                "export_design_evidence_package",
                "generate_contrastive_dpo_dataset",
                "review_compliance",
            }
        ),
        instructions=(
            "ACTIVE PHASE: BOM, MANUFACTURING & DESIGN EVIDENCE EXPORT.\n"
            "Use lookup_offline_part first (100% offline SQLite). Only call lookup_live_bom_stock when "
            "explicitly requested and online connectors are enabled. Export BOM, Gerbers/Drills, and "
            "the Design Evidence Package with human sign-off checklist."
        ),
    ),
}

_PHASE_KEYWORDS: dict[PhaseName, tuple[tuple[str, int], ...]] = {
    "export": (
        ("gerber", 4),
        ("drill", 3),
        ("manufacturing", 4),
        ("export_manufacturing", 5),
        ("export bom", 4),
        ("export_bom", 5),
        ("bill of materials", 4),
        ("bom", 3),
        ("evidence package", 5),
        ("export_design_evidence", 5),
        ("cpl", 3),
        ("pick and place", 3),
        ("lcsc", 3),
        ("mouser", 3),
        ("digikey", 3),
    ),
    "repair": (
        ("rollback", 5),
        ("undo", 4),
        ("checkpoint", 4),
        ("session diff", 4),
        ("repair", 4),
        ("auto_fix", 4),
    ),
    "verify": (
        ("spice", 4),
        ("ngspice", 5),
        ("simulate", 4),
        ("simulation", 4),
        ("thermal", 4),
        ("ipc-2221", 5),
        ("power audit", 4),
        ("visual", 4),
        ("sign-off", 4),
        ("signoff", 4),
        ("dfm", 3),
        ("final check", 3),
        ("audit", 3),
    ),
    "layout": (
        ("pcb", 3),
        ("footprint", 4),
        ("place_footprint", 5),
        ("board outline", 4),
        ("auto_size", 4),
        ("constraint", 3),
        ("set_board_constraints", 5),
        ("drc", 4),
        ("run_drc", 5),
        ("courtyard", 3),
        ("silkscreen", 3),
        ("stackup", 3),
        ("4-layer", 3),
        ("2-layer", 3),
        ("copper", 2),
        ("zone", 2),
        ("pour", 2),
        ("via", 2),
        ("impedance", 3),
        ("trace width", 3),
        ("clearance", 2),
        ("placement", 3),
        ("route", 2),
        ("routing", 2),
        ("keepout", 3),
        ("selected", 3),
        ("selection", 3),
        ("refill", 3),
        ("live board", 4),
        ("move footprint", 4),
        ("ipc", 3),
    ),
    "schematic": (
        ("schematic", 4),
        ("symbol", 3),
        ("search_symbols", 5),
        ("add_component", 5),
        ("connect_component", 5),
        ("attach_power", 5),
        ("power symbol", 4),
        ("pwr_flag", 4),
        ("net label", 4),
        ("no_connect", 4),
        ("wire", 3),
        ("wiring", 3),
        ("pin", 2),
        ("erc", 4),
        ("run_erc", 5),
        ("auto_fix", 4),
        ("schematic_rules", 5),
        ("check_schematic", 5),
        ("create project", 3),
        ("create_project", 5),
        ("new project", 3),
        ("place component", 3),
        ("add resistor", 3),
        ("add capacitor", 3),
    ),
    "architect": (
        ("ohm", 4),
        ("voltage divider", 4),
        ("led resistor", 4),
        ("series resistor", 3),
        ("rc filter", 4),
        ("lowpass", 4),
        ("low-pass", 4),
        ("cutoff", 3),
        ("calculate", 3),
        ("datasheet", 3),
        ("search_project_documents", 5),
        ("search_kicad_docs", 5),
        ("compliance", 3),
        ("fcc", 3),
        ("bis", 2),
        ("wpc", 3),
        ("rohs", 3),
        ("kicad status", 4),
        ("get_kicad_status", 5),
        ("status", 2),
        ("checklist", 3),
        ("architecture", 3),
        ("power budget", 3),
        ("plan", 2),
        ("recommend", 2),
        ("choose", 2),
    ),
}

_PHASE_PRIORITY: tuple[PhaseName, ...] = ("export", "repair", "verify", "layout", "schematic", "architect")


def _score_phase(text: str, keywords: tuple[tuple[str, int], ...]) -> int:
    score = 0
    for phrase, weight in keywords:
        if " " in phrase or "_" in phrase or "-" in phrase:
            if phrase in text:
                score += weight
        else:
            if re.search(rf"\b{re.escape(phrase)}\b", text):
                score += weight
    return score


def classify_phase(
    user_message: str,
    current_phase: PhaseName = "architect",
) -> PhaseName:
    """Deterministically route a user message to the best EDA agent phase.

    Keeps ``current_phase`` on short follow-ups that do not contain strong
    domain signals so multi-turn conversations stay grounded in their phase.
    """
    lowered = user_message.strip().lower()
    if not lowered:
        return current_phase

    scores: dict[PhaseName, int] = {
        phase: _score_phase(lowered, _PHASE_KEYWORDS[phase])
        for phase in _PHASE_PRIORITY
    }
    best_score = max(scores.values())
    if best_score <= 0:
        return current_phase

    for phase in _PHASE_PRIORITY:
        if scores[phase] == best_score:
            return phase
    return current_phase


def resolve_phase(
    phase_mode: str,
    user_message: str,
    current_phase: PhaseName = "architect",
) -> PhaseName | Literal["all"]:
    """Resolve the active phase for a turn given a configured mode."""
    normalized = phase_mode.strip().lower()
    if normalized == "all":
        return "all"
    if normalized in PHASE_SPECS:
        return normalized  # type: ignore[return-value]
    if normalized == "auto":
        return classify_phase(user_message, current_phase=current_phase)
    raise ValueError(
        f"Invalid phase_mode '{phase_mode}'. Expected one of: {', '.join(VALID_PHASE_MODES)}."
    )


def build_phase_system_prompt(base_prompt: str, phase: PhaseName | Literal["all"]) -> str:
    """Combine concise base instructions with the active phase directive."""
    base = (base_prompt or "You are a KiCad 10 design assistant running offline on localhost.").strip()
    if phase == "all":
        return base
    spec = PHASE_SPECS[phase]
    return f"{base}\n\n{spec.instructions}"
