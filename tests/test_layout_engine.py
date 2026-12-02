import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.core import empty_board_text
from kicad_mcp.layout_engine import (
    add_copper_zone_and_stitching,
    calculate_controlled_impedance,
    optimize_placement,
    run_local_autorouter,
)
from kicad_mcp.ollama_chat import MUTATING_TOOLS, build_ollama_tool_schemas


def _write_demo_project(workspace: Path, name: str = "demo_phase3") -> Path:
    proj_dir = workspace / name
    proj_dir.mkdir(parents=True, exist_ok=True)
    pro_file = proj_dir / f"{name}.kicad_pro"
    pro_file.write_text(json.dumps({"net_settings": {"classes": []}}, indent=2), encoding="utf-8")

    base_pcb = empty_board_text(60.0, 40.0, copper_layers=2)
    extra_nets = '\t(net 1 "GND")\n\t(net 2 "+3V3")\n\t(net 3 "SIG_A")\n'
    footprints = """
\t(footprint "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
\t\t(layer "F.Cu")
\t\t(at 105 120)
\t\t(property "Reference" "J1" (at 0 0) (layer "F.SilkS"))
\t\t(property "Value" "USB_CONN" (at 0 0) (layer "F.Fab"))
\t\t(pad "1" thru_hole rect (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") (net 2 "+3V3"))
\t\t(pad "2" thru_hole oval (at 0 2.54) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") (net 1 "GND"))
\t)
\t(footprint "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
\t\t(layer "F.Cu")
\t\t(at 150 132)
\t\t(property "Reference" "U1" (at 0 0) (layer "F.SilkS"))
\t\t(property "Value" "ESP32_MOD" (at 0 0) (layer "F.Fab"))
\t\t(pad "1" smd rect (at -2 0) (size 1.5 0.6) (layers "F.Cu" "F.Paste" "F.Mask") (net 2 "+3V3"))
\t\t(pad "2" smd rect (at 2 0) (size 1.5 0.6) (layers "F.Cu" "F.Paste" "F.Mask") (net 3 "SIG_A"))
\t)
\t(footprint "Capacitor_SMD:C_0603_1608Metric"
\t\t(layer "F.Cu")
\t\t(at 110 105)
\t\t(property "Reference" "C1" (at 0 0) (layer "F.SilkS"))
\t\t(property "Value" "100nF" (at 0 0) (layer "F.Fab"))
\t\t(pad "1" smd roundrect (at -0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (net 2 "+3V3"))
\t\t(pad "2" smd roundrect (at 0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (net 1 "GND"))
\t)
\t(footprint "Resistor_SMD:R_0603_1608Metric"
\t\t(layer "F.Cu")
\t\t(at 112 135)
\t\t(property "Reference" "R1" (at 0 0) (layer "F.SilkS"))
\t\t(property "Value" "10k" (at 0 0) (layer "F.Fab"))
\t\t(pad "1" smd roundrect (at -0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (net 3 "SIG_A"))
\t\t(pad "2" smd roundrect (at 0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (net 1 "GND"))
\t)
"""
    close_idx = base_pcb.rfind(")")
    pcb_text = base_pcb[:close_idx] + "\n" + extra_nets + footprints + "\n)\n"
    (proj_dir / f"{name}.kicad_pcb").write_text(pcb_text, encoding="utf-8")
    return proj_dir


class LayoutEngineTests(unittest.TestCase):
    def test_controlled_impedance_microstrip_and_diff_pair_and_netclass_write(self):
        # JLC04161H 4-layer stackup: h=0.21mm, er=4.6, t=0.035mm => 50 Ohm ~ 0.30-0.38mm
        res50 = calculate_controlled_impedance(
            target_ohm=50.0,
            dielectric_height_mm=0.21,
            er=4.6,
            copper_thickness_mm=0.035,
            mode="microstrip",
        )
        self.assertAlmostEqual(res50["achieved_ohm"], 50.0, delta=0.5)
        self.assertTrue(0.25 <= res50["trace_width_mm"] <= 0.45)

        res90 = calculate_controlled_impedance(
            target_ohm=90.0,
            dielectric_height_mm=0.21,
            er=4.6,
            copper_thickness_mm=0.035,
            mode="diff_microstrip",
            diff_gap_mm=0.15,
        )
        self.assertAlmostEqual(res90["achieved_ohm"], 90.0, delta=0.5)
        self.assertGreater(res90["trace_width_mm"], 0.1)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_demo_project(ws, "imp_demo")
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                applied = calculate_controlled_impedance(
                    target_ohm=50.0,
                    project_name="imp_demo",
                    netclass_name="RF_50Ohm",
                )
            self.assertEqual(applied["applied_netclass"], "RF_50Ohm")
            pro_data = json.loads((ws / "imp_demo" / "imp_demo.kicad_pro").read_text(encoding="utf-8"))
            names = [c["name"] for c in pro_data["net_settings"]["classes"]]
            self.assertIn("RF_50Ohm", names)

    def test_optimize_placement_locks_anchors_and_reduces_hpwl(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_demo_project(ws, "place_demo")
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                dry = optimize_placement("place_demo", iterations=300, apply_changes=False)
                self.assertIn("J1", dry["locked_anchors"])
                self.assertFalse(dry["applied"])
                self.assertLessEqual(dry["final_weighted_hpwl_mm"], dry["initial_weighted_hpwl_mm"])

                applied = optimize_placement("place_demo", iterations=300, apply_changes=True)
                self.assertTrue(applied["applied"])
                self.assertTrue(len(applied["proposed_moves"]) > 0)
                moved_refs = {m["reference"] for m in applied["proposed_moves"]}
                self.assertNotIn("J1", moved_refs)

    def test_copper_zone_keepout_and_via_stitching(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_demo_project(ws, "pour_demo")
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                res = add_copper_zone_and_stitching(
                    "pour_demo",
                    net_name="GND",
                    layers=["B.Cu"],
                    add_via_stitching=True,
                    max_freq_ghz=2.4,
                    via_pitch_mm=5.0,
                    keepout_box_mm=(45.0, 0.0, 60.0, 15.0),
                )
            self.assertEqual(res["net_name"], "GND")
            self.assertTrue(res["keepout_added"])
            self.assertGreater(res["vias_added"], 10)
            pcb_text = (ws / "pour_demo" / "pour_demo.kicad_pcb").read_text(encoding="utf-8")
            self.assertIn('(net_name "GND")', pcb_text)
            self.assertIn("(copperpour not_allowed)", pcb_text)
            self.assertIn("(via (at ", pcb_text)

    def test_run_local_autorouter_reports_missing_engine_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_demo_project(ws, "route_demo")
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}), patch(
                "kicad_mcp.layout_engine._find_local_freerouting_jar", return_value=None
            ), patch("kicad_mcp.layout_engine.shutil.which", return_value=None):
                res = run_local_autorouter("route_demo")
            self.assertFalse(res["ok"])
            self.assertFalse(res["installed"])
            self.assertIn("freerouting", res["install_instructions"].lower())

    def test_phase3_tools_registered_and_guarded(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "calculate_controlled_impedance",
                "optimize_placement",
                "add_copper_zone_and_stitching",
                "run_local_autorouter",
            }.issubset(names)
        )
        self.assertIn("optimize_placement", MUTATING_TOOLS)
        self.assertIn("add_copper_zone_and_stitching", MUTATING_TOOLS)
        self.assertIn("run_local_autorouter", MUTATING_TOOLS)


if __name__ == "__main__":
    unittest.main()
