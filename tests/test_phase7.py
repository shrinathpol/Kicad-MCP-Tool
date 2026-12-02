import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_mcp.bom_online import ALLOWED_BOM_HOSTS, lookup_live_bom_stock, sanitize_mpn
from kicad_mcp.ollama_chat import build_ollama_tool_schemas
from kicad_mcp.server import create_project
from kicad_mcp.verification_engine import inspect_visual_layout


class Phase7Tests(unittest.TestCase):
    def test_live_bom_blocked_in_offline_mode_by_default(self):
        with patch("kicad_mcp.bom_online.load_settings", return_value={"allow_online_apis": False}):
            res = lookup_live_bom_stock("ESP32-WROOM-32E")
        self.assertFalse(res["ok"])
        self.assertTrue(res["blocked_offline"])

    def test_sanitize_mpn_and_mocked_mouser_lookup(self):
        self.assertEqual(sanitize_mpn("  ESP32-WROOM-32E (secret) "), "ESP32-WROOM-32Esecret")
        self.assertIn("api.mouser.com", ALLOWED_BOM_HOSTS)
        fake_settings = {
            "allow_online_apis": True,
            "connectors": {"mouser_api_key": "test-mouser-key"},
        }
        fake_resp = {
            "SearchResults": {
                "Parts": [
                    {
                        "ManufacturerPartNumber": "ESP32-WROOM-32E-N4",
                        "Manufacturer": "Espressif",
                        "Availability": "12000 In Stock",
                        "LifecycleStatus": "Active",
                        "DataSheetUrl": "https://example.com/ds.pdf",
                        "PriceBreaks": [{"Price": "$3.10"}],
                    }
                ]
            }
        }
        with patch("kicad_mcp.bom_online.load_settings", return_value=fake_settings), patch(
            "kicad_mcp.bom_online._post_allowlisted_json", return_value=fake_resp
        ):
            res = lookup_live_bom_stock("ESP32-WROOM-32E-N4", provider="mouser")
        self.assertTrue(res["ok"])
        self.assertEqual(res["provider"], "mouser")
        self.assertEqual(res["results"][0]["unit_price"], "$3.10")

    def test_visual_layout_png_raster_and_mocked_vlm_critique(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            with patch.dict(os.environ, {"KICAD_MCP_WORKSPACE": str(ws)}):
                create_project("vlm_demo", width_mm=40.0, height_mm=30.0, copper_layers=2)
                with patch(
                    "kicad_mcp.verification_engine._query_local_vlm_critic",
                    return_value={"model": "qwen3.5:2b", "image": "page1.png", "critique": "PASS: Clean layout."},
                ) as mock_vlm:
                    res = inspect_visual_layout(
                        "vlm_demo",
                        target="schematic",
                        render_png=True,
                        use_vlm=True,
                        vlm_model="qwen3.5:2b",
                    )
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(len(res["png_files"]), 1)
        self.assertEqual(len(res["vlm_reviews"]), 1)
        self.assertIn("PASS", res["vlm_reviews"][0]["critique"])
        mock_vlm.assert_called_once()

    def test_lookup_live_bom_stock_registered_in_mcp(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertIn("lookup_live_bom_stock", names)


if __name__ == "__main__":
    unittest.main()
