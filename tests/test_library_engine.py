import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.library_engine import (
    PackageDimSpec,
    PinSpec,
    generate_ipc7351_footprint,
    generate_kicad_symbol,
    infer_pin_electrical_type,
    validate_pinout_invariants,
)
from kicad_mcp.ollama_chat import MUTATING_TOOLS, build_ollama_tool_schemas


class LibraryEngineTests(unittest.TestCase):
    def test_deterministic_pin_electrical_type_inference(self):
        self.assertEqual(infer_pin_electrical_type("VDD_3V3"), "power_in")
        self.assertEqual(infer_pin_electrical_type("GND"), "power_in")
        self.assertEqual(infer_pin_electrical_type("EP"), "power_in")
        self.assertEqual(infer_pin_electrical_type("VOUT"), "power_out")
        self.assertEqual(infer_pin_electrical_type("SDA"), "bidirectional")
        self.assertEqual(infer_pin_electrical_type("GPIO12"), "bidirectional")
        self.assertEqual(infer_pin_electrical_type("TXD"), "output")
        self.assertEqual(infer_pin_electrical_type("NRST"), "input")
        self.assertEqual(infer_pin_electrical_type("NC"), "no_connect")

    def test_pinout_invariants_reject_missing_and_duplicate_pins(self):
        with self.assertRaises(ValueError):
            validate_pinout_invariants(
                [PinSpec(number="1", name="VDD"), PinSpec(number="3", name="GND")],
                expected_pin_count=3,
            )
        with self.assertRaises(ValueError):
            validate_pinout_invariants(
                [PinSpec(number="1", name="VDD"), PinSpec(number="1", name="GND")],
                expected_pin_count=2,
            )
        valid = validate_pinout_invariants(
            [
                PinSpec(number="1", name="VDD"),
                PinSpec(number="2", name="GND"),
                PinSpec(number="3", name="EP"),
            ],
            expected_pin_count=2,
            has_exposed_pad=True,
        )
        self.assertEqual(len(valid), 3)

    def test_generate_kicad_symbol_passes_klc_100mil_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "lib_demo").mkdir()
            pins = [
                {"number": "1", "name": "VDD"},
                {"number": "2", "name": "EN"},
                {"number": "3", "name": "SDA"},
                {"number": "4", "name": "SCL"},
                {"number": "5", "name": "TXD"},
                {"number": "6", "name": "RXD"},
                {"number": "7", "name": "NC"},
                {"number": "8", "name": "GND"},
            ]
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                res = generate_kicad_symbol(
                    "lib_demo",
                    "TEST_SENSOR_8",
                    pins,
                    expected_pin_count=8,
                    footprint_id="lib_demo:TEST_SENSOR_8_SOIC-8",
                )
            self.assertTrue(Path(res["symbol_file"]).is_file())
            self.assertTrue(res["klc_check"]["passed"], res["klc_check"])
            self.assertEqual(res["pin_count"], 8)

    def test_generate_ipc7351_qfn_with_windowpane_paste_thermal_vias_and_bottom_view_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "qfn_demo").mkdir()
            spec = {
                "part_name": "DEMO_RF",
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
            }
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                res = generate_ipc7351_footprint("qfn_demo", spec)
            self.assertTrue(Path(res["footprint_file"]).is_file())
            self.assertTrue(res["mirrored_from_bottom_view"])
            self.assertTrue(50.0 <= res["ep_paste_coverage_percent"] <= 70.0)
            self.assertGreater(res["thermal_vias_added"], 0)
            self.assertTrue(res["klc_check"]["passed"], res["klc_check"])

    def test_package_dim_spec_rejects_invalid_geometry(self):
        with self.assertRaises(ValueError):
            PackageDimSpec(
                part_name="BAD_QFN",
                package_family="QFN",
                pin_count=10,  # not divisible by 4
                body_x_mm=3.0,
                body_y_mm=3.0,
                pitch_mm=0.5,
                lead_width_mm=0.25,
                lead_length_mm=0.4,
            )

    def test_phase4_tools_registered_and_guarded(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "extract_datasheet_part_spec",
                "generate_custom_symbol",
                "generate_ipc7351_footprint",
            }.issubset(names)
        )
        self.assertIn("generate_custom_symbol", MUTATING_TOOLS)
        self.assertIn("generate_ipc7351_footprint", MUTATING_TOOLS)


if __name__ == "__main__":
    unittest.main()
