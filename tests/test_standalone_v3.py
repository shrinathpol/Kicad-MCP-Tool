import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.agent_router import classify_phase
from kicad_mcp.embedded_engine import invoke_direct_tool
from kicad_mcp.evidence_package import DesignIR, export_design_evidence_package
from kicad_mcp.ollama_chat import build_ollama_tool_schemas
from kicad_mcp.session_store import SessionStore, assert_safe_workspace_path


class StandaloneV3Tests(unittest.TestCase):
    def test_session_store_checkpoint_diff_and_byte_identical_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj = ws / "demo_cp"
            proj.mkdir()
            sch = proj / "demo_cp.kicad_sch"
            original = b"(kicad_sch (version 20250114) (paper \"A4\"))\n"
            sch.write_bytes(original)

            store = SessionStore(ws_root=ws)
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                cp = store.create_checkpoint("demo_cp", label="before_edit")
                self.assertTrue(cp["ok"])
                self.assertEqual(cp["file_count"], 1)

                sch.write_bytes(b"(kicad_sch (version 20250114) (paper \"A3\"))\n")
                diff = store.get_session_diff("demo_cp", cp["checkpoint_id"])
                self.assertEqual(diff["changed_count"], 1)

                rb = store.rollback_checkpoint("demo_cp", cp["checkpoint_id"])
                self.assertTrue(rb["ok"])
                self.assertEqual(sch.read_bytes(), original)

    def test_workspace_confinement_rejects_unc_and_device_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            with self.assertRaises(ValueError):
                assert_safe_workspace_path(Path(r"\\server\share\board.kicad_pcb"), ws)
            with self.assertRaises(ValueError):
                assert_safe_workspace_path(ws / "CON.kicad_sch", ws)

    def test_embedded_direct_tool_strips_unexpected_kwargs(self):
        res = invoke_direct_tool(
            "calculate_ohms_law",
            {"voltage_v": 5.0, "resistance_ohm": 1000.0, "hallucinated_param": "ignored"},
        )
        self.assertTrue(res["ok"], res)
        self.assertAlmostEqual(res["result"]["current_a"], 0.005, places=5)

    def test_design_ir_and_evidence_package_export(self):
        ir = DesignIR(project_name="demo_ir", requirements=["5V USB-C", "ESP32"])
        self.assertEqual(ir.project_name, "demo_ir")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj = ws / "ev_demo"
            proj.mkdir()
            (proj / "ev_demo.kicad_pro").write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                res = export_design_evidence_package("ev_demo")
            self.assertTrue(res["ok"])
            self.assertTrue(Path(res["manifest_file"]).is_file())
            self.assertTrue(Path(res["checklist_file"]).is_file())

    def test_six_phase_router_and_new_tools_registered(self):
        self.assertEqual(classify_phase("Rollback last checkpoint"), "repair")
        self.assertEqual(classify_phase("Export Gerber manufacturing files and BOM"), "export")
        self.assertEqual(classify_phase("Run ngspice simulation and IPC-2221 thermal audit"), "verify")
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "create_checkpoint",
                "rollback_checkpoint",
                "get_session_diff",
                "export_design_evidence_package",
            }.issubset(names)
        )


if __name__ == "__main__":
    unittest.main()
