from __future__ import annotations

import os
import re
import uuid
from pathlib import Path


_PROJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def workspace_root() -> Path:
    root = Path(os.environ.get("KICAD_MCP_WORKSPACE", Path.cwd())).expanduser()
    return root.resolve()


def project_path(project_name: str, root: Path | None = None) -> Path:
    if not _PROJECT_NAME.fullmatch(project_name):
        raise ValueError(
            "Project name must be 1-64 characters and contain only letters, "
            "numbers, underscores, or hyphens."
        )
    base = (root or workspace_root()).resolve()
    candidate = base / project_name
    if candidate.is_symlink():
        raise ValueError("Project directory must not be a symbolic link.")
    project = candidate.resolve()
    if project.parent != base:
        raise ValueError("Project path must remain inside the configured workspace.")
    return project


def empty_board_text(
    width_mm: float = 50.0,
    height_mm: float = 35.0,
    copper_layers: int = 2,
) -> str:
    if not (20 <= width_mm <= 500 and 20 <= height_mm <= 500):
        raise ValueError("Board dimensions must be between 20 mm and 500 mm.")
    if isinstance(copper_layers, bool) or not isinstance(copper_layers, int):
        raise ValueError("copper_layers must be an integer.")
    if copper_layers != 1 and not (
        2 <= copper_layers <= 32 and copper_layers % 2 == 0
    ):
        raise ValueError(
            "copper_layers must be 1 (single-sided) or an even number from 2 to 32."
        )
    stack_layers = max(copper_layers, 2)
    inner_layers = "".join(
        f'    ({index} "In{index}.Cu" signal)\n'
        for index in range(1, stack_layers - 1)
    )
    board_id = str(uuid.uuid4())
    return f'''(kicad_pcb
  (version 20241229)
  (generator "kicad-mcp")
  (general (thickness 1.6))
  (paper "A4")
  (layers
    (0 "F.Cu" signal)
{inner_layers}    (31 "B.Cu" signal)
    (32 "B.Adhes" user)
    (33 "F.Adhes" user)
    (34 "B.Paste" user)
    (35 "F.Paste" user)
    (36 "B.SilkS" user)
    (37 "F.SilkS" user)
    (38 "B.Mask" user)
    (39 "F.Mask" user)
    (40 "Dwgs.User" user)
    (41 "Cmts.User" user)
    (42 "Eco1.User" user)
    (43 "Eco2.User" user)
    (44 "Edge.Cuts" user)
    (45 "Margin" user)
    (46 "B.CrtYd" user)
    (47 "F.CrtYd" user)
    (48 "B.Fab" user)
    (49 "F.Fab" user)
  )
  (setup
    (pad_to_mask_clearance 0)
  )
  (net 0 "")
  (gr_rect
    (start 100 100)
    (end {100 + width_mm:g} {100 + height_mm:g})
    (stroke (width 0.05) (type default))
    (fill none)
    (layer "Edge.Cuts")
    (uuid "{board_id}")
  )
)
'''


def compliance_questions(
    target_markets: list[str] | None = None,
    standards: list[str] | None = None,
) -> dict[str, object]:
    markets = [item.strip() for item in (target_markets or []) if item.strip()]
    named_standards = [item.strip() for item in (standards or []) if item.strip()]
    questions: list[str] = []
    if not markets:
        questions.append(
            "Which countries or markets will this product be sold or deployed in?"
        )
    if not named_standards:
        questions.append(
            "What product category and required standards or certification targets "
            "apply (for example EMC, radio, safety, or environmental requirements)?"
        )
    return {
        "status": "needs_user_input" if questions else "advisory_only",
        "questions_for_user": questions,
        "target_markets": markets,
        "standards": named_standards,
        "checks": [
            "KiCad ERC checks schematic electrical-rule consistency.",
            "KiCad DRC checks PCB constraints configured in the board/project.",
            "The EMC checklist is advisory and has not been assessed against the "
            "design or any standard.",
        ],
        "emc_advisory_checklist": [
            {
                "area": "return paths",
                "question": "Are high-frequency return paths continuous and close "
                "to their signal paths, without plane splits under fast signals?",
                "status": "not_assessed",
            },
            {
                "area": "switching and clock noise",
                "question": "Are switching loops and clock/high-edge-rate nets kept "
                "compact and separated from sensitive inputs and connectors?",
                "status": "not_assessed",
            },
            {
                "area": "power integrity",
                "question": "Are decoupling capacitors placed close to IC supply pins "
                "with short supply and return connections?",
                "status": "not_assessed",
            },
            {
                "area": "external interfaces",
                "question": "Are cable-connected interfaces reviewed for filtering, "
                "ESD/surge protection, and an intentional chassis/ground return?",
                "status": "not_assessed",
            },
            {
                "area": "enclosure and test plan",
                "question": "Are enclosure seams, apertures, cable shielding, "
                "antenna coexistence, and required emissions/immunity tests covered?",
                "status": "not_assessed",
            },
        ],
        "review_completed": False,
        "limitations": [
            "This tool does not certify regulatory compliance.",
            "ERC/DRC results are not substitutes for EMC, safety, radio, or "
            "environmental laboratory testing.",
        ],
    }
