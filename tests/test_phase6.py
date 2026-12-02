import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.bom_offline import create_sample_offline_parts_db, lookup_offline_part
from kicad_mcp.dpo_pipeline import generate_contrastive_dpo_dataset
from kicad_mcp.fab_profiles import apply_fab_profile, list_fab_profiles
from kicad_mcp.ollama_chat import MUTATING_TOOLS, build_ollama_tool_schemas
from kicad_mcp.server import create_project, run_drc


class Phase6Tests(unittest.TestCase):
    def test_list_and_apply_fab_profile_passes_real_kicad10_drc(self):
        listed = list_fab_profiles()
        names = {p["name"] for p in listed["profiles"]}
        self.assertTrue(
            {"jlcpcb_2L_std", "jlcpcb_4L_jlc04161h", "pcbway_4L", "eurocircuits_class6"}.issubset(
                names
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                create_project("fab_demo", width_mm=50.0, height_mm=40.0, copper_layers=4)
                res = apply_fab_profile("fab_demo", "jlcpcb_4L_jlc04161h")
                self.assertTrue(Path(res["dru_file"]).is_file())
                pro_data = json.loads(Path(res["project_file"]).read_text(encoding="utf-8"))
                self.assertEqual(pro_data["board"]["design_settings"]["rules"]["min_track_width"], 0.09)
                self.assertEqual(pro_data["board"]["design_settings"]["rules"]["min_copper_edge_clearance"], 0.5)

                # Verify KiCad 10 parses our custom .kicad_dru with zero DRC errors
                drc = run_drc("fab_demo")
                self.assertTrue(drc["success"], drc)

    def test_offline_sqlite_part_lookup_and_basic_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = create_sample_offline_parts_db(Path(tmp) / "lcsc_parts.sqlite")
            res_all = lookup_offline_part("ESP32", db_path=str(db_file))
            self.assertTrue(res_all["ok"])
            self.assertTrue(res_all["offline"])
            self.assertEqual(res_all["match_count"], 1)
            self.assertEqual(res_all["results"][0]["lcsc"], "C82899")

            res_basic = lookup_offline_part("ESP32", db_path=str(db_file), basic_only=True)
            self.assertTrue(res_basic["ok"])
            self.assertEqual(res_basic["match_count"], 0)

            res_cap = lookup_offline_part("100nF", db_path=str(db_file), basic_only=True)
            self.assertEqual(res_cap["match_count"], 1)
            self.assertEqual(res_cap["results"][0]["lcsc"], "C14663")

    def test_generate_contrastive_dpo_dataset_writes_valid_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "dpo_pairs.jsonl"
            res = generate_contrastive_dpo_dataset(str(out_file))
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["pair_count"], 6)
            lines = out_file.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), res["pair_count"])
            first = json.loads(lines[0])
            self.assertTrue({"prompt", "chosen", "rejected"}.issubset(first.keys()))

    def test_phase6_tools_registered_and_guarded(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "list_fab_profiles",
                "apply_fab_profile",
                "lookup_offline_part",
                "generate_contrastive_dpo_dataset",
            }.issubset(names)
        )
        self.assertIn("apply_fab_profile", MUTATING_TOOLS)


if __name__ == "__main__":
    unittest.main()
