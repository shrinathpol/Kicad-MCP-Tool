import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.core import empty_board_text
from kicad_mcp.ollama_chat import MUTATING_TOOLS, build_ollama_tool_schemas
from kicad_mcp.server import create_project
from kicad_mcp.verification_engine import (
    audit_power_and_thermal,
    create_hierarchical_sheet,
    inspect_visual_layout,
    ipc2221_max_current_a,
    ipc2221_required_width_mm,
    run_spice_sim,
)


class VerificationEngineTests(unittest.TestCase):
    def test_ngspice_op_simulation_solves_voltage_divider(self):
        deck = """
* Simple 12V to 6V voltage divider
V1 in 0 DC 12
R1 in out 10k
R2 out 0 10k
.op
.end
"""
        res = run_spice_sim(deck, analysis="op")
        self.assertTrue(res["ok"], res)
        self.assertIn("out", res["values"])
        self.assertAlmostEqual(res["values"]["out"], 6.0, places=2)

    def test_ipc2221_audit_flags_undersized_track_and_passes_wide_track(self):
        # 1 oz external, 10C rise: 1.0 mm (~39.4 mil) carries ~2.6-2.9 A
        cap_1mm = ipc2221_max_current_a(1.0, copper_oz=1.0, delta_t_c=10.0, internal_layer=False)
        self.assertTrue(2.0 <= cap_1mm <= 3.5)
        req_3a = ipc2221_required_width_mm(3.0, copper_oz=1.0, delta_t_c=10.0, internal_layer=False)
        self.assertGreater(req_3a, 1.0)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj_dir = ws / "pwr_audit"
            proj_dir.mkdir()
            base_pcb = empty_board_text(60.0, 40.0, copper_layers=2)
            extra = (
                '\t(net 1 "+BATT")\n'
                '\t(net 2 "+3V3")\n'
                '\t(segment (start 105 110) (end 145 110) (width 0.25) (layer "F.Cu") (net 1))\n'
                '\t(segment (start 105 120) (end 145 120) (width 1.50) (layer "F.Cu") (net 2))\n'
            )
            idx = base_pcb.rfind(")")
            (proj_dir / "pwr_audit.kicad_pcb").write_text(
                base_pcb[:idx] + "\n" + extra + ")\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                audit = audit_power_and_thermal(
                    "pwr_audit",
                    {"+BATT": 3.0, "+3V3": 0.5},
                    copper_oz=1.0,
                    max_temp_rise_c=10.0,
                )
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["error_count"], 1)
        self.assertEqual(audit["net_summaries"]["+BATT"]["undersized_segments"], 1)
        self.assertEqual(audit["net_summaries"]["+3V3"]["undersized_segments"], 0)

    def test_hierarchical_sheet_and_visual_svg_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                create_project("hier_demo", width_mm=50.0, height_mm=40.0, copper_layers=2)
                hres = create_hierarchical_sheet(
                    "hier_demo",
                    sheet_name="Power_BMS",
                    filename="01_Power_BMS.kicad_sch",
                    pins=[
                        {"name": "VBAT_IN", "direction": "input"},
                        {"name": "VOUT_5V", "direction": "output"},
                    ],
                )
                self.assertTrue(Path(hres["sub_schematic"]).is_file())
                self.assertEqual(hres["pin_count"], 2)

                vis = inspect_visual_layout("hier_demo", target="schematic")
                self.assertTrue(vis["ok"], vis)
                self.assertGreaterEqual(len(vis["svg_files"]), 1)

    def test_phase5_tools_registered_and_guarded(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "export_spice_netlist",
                "run_spice_sim",
                "audit_power_and_thermal",
                "create_hierarchical_sheet",
                "inspect_visual_layout",
            }.issubset(names)
        )
        self.assertIn("create_hierarchical_sheet", MUTATING_TOOLS)


if __name__ == "__main__":
    unittest.main()
