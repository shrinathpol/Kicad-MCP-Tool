import unittest
from unittest.mock import patch

from kicad_mcp.agent_router import (
    PHASE_SPECS,
    classify_phase,
    resolve_phase,
)
from kicad_mcp.ollama_chat import (
    MUTATING_TOOLS,
    OllamaChatSession,
    build_ollama_tool_schemas,
    dispatch_tool_call,
    validate_ollama_host,
)


class OllamaChatTests(unittest.TestCase):
    def test_validate_ollama_host_enforces_loopback_by_default(self):
        self.assertEqual(
            validate_ollama_host("http://127.0.0.1:11434/"),
            "http://127.0.0.1:11434",
        )
        self.assertEqual(
            validate_ollama_host("http://localhost:11434"),
            "http://localhost:11434",
        )
        with self.assertRaises(ValueError):
            validate_ollama_host("http://192.168.1.50:11434")
        with self.assertRaises(ValueError):
            validate_ollama_host("ftp://127.0.0.1:11434")
        self.assertEqual(
            validate_ollama_host("https://ollama.example.com/", allow_remote=True),
            "https://ollama.example.com",
        )

    def test_build_ollama_tool_schemas_exposes_kicad_tools(self):
        schemas = build_ollama_tool_schemas()
        names = {item["function"]["name"] for item in schemas}
        self.assertTrue(
            {"get_kicad_status", "create_project", "run_erc", "run_drc"}.issubset(
                names
            )
        )
        for item in schemas:
            self.assertEqual(item["type"], "function")
            self.assertIn("parameters", item["function"])

    def test_dispatch_tool_call_handles_unknown_tool_and_bad_args(self):
        unknown = dispatch_tool_call("nonexistent_tool", {})
        self.assertFalse(unknown["ok"])

        bad_args = dispatch_tool_call("create_project", "not-valid-json")
        self.assertFalse(bad_args["ok"])

    def test_session_executes_mocked_tool_call_round_trip(self):
        responses = iter(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "get_kicad_status",
                                    "arguments": {},
                                }
                            }
                        ],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": "KiCad 10.0.8 CLI is ready.",
                    }
                },
            ]
        )

        with patch(
            "kicad_mcp.ollama_chat._http_json",
            side_effect=lambda *args, **kwargs: next(responses),
        ), patch(
            "kicad_mcp.ollama_chat.dispatch_tool_call",
            return_value={"ok": True, "result": {"kicad_cli_version": "10.0.8"}},
        ) as mock_dispatch:
            session = OllamaChatSession(model="qwen2.5:0.5b-instruct")
            result = session.send("Check KiCad status")

        mock_dispatch.assert_called_once_with("get_kicad_status", {})
        self.assertEqual(result["reply"], "KiCad 10.0.8 CLI is ready.")
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertEqual(result["tool_calls"][0]["name"], "get_kicad_status")

    def test_mutating_tool_confirmation_blocks_declined_execution(self):
        self.assertIn("create_project", MUTATING_TOOLS)
        self.assertIn("auto_size_board_outline", MUTATING_TOOLS)
        responses = iter(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "create_project",
                                    "arguments": {"project_name": "demo"},
                                }
                            }
                        ],
                    }
                },
                {
                    "message": {
                        "role": "assistant",
                        "content": "Okay, I did not create the project.",
                    }
                },
            ]
        )

        with patch(
            "kicad_mcp.ollama_chat._http_json",
            side_effect=lambda *args, **kwargs: next(responses),
        ), patch("kicad_mcp.ollama_chat.dispatch_tool_call") as mock_dispatch:
            session = OllamaChatSession(
                model="qwen2.5:0.5b-instruct",
                confirm_mutating_tool=lambda name, args: False,
            )
            result = session.send("Create project demo")

        mock_dispatch.assert_not_called()
        self.assertEqual(len(result["tool_calls"]), 1)
        self.assertTrue(result["tool_calls"][0]["outcome"]["declined"])
        self.assertEqual(result["reply"], "Okay, I did not create the project.")

    def test_agent_router_classifies_phases_and_keeps_sticky_followups(self):
        self.assertEqual(
            classify_phase("Calculate a 12V to 3.3V voltage divider"),
            "architect",
        )
        self.assertEqual(
            classify_phase("Add resistor R1 and run ERC on the schematic"),
            "schematic",
        )
        self.assertEqual(
            classify_phase("Place footprints and set PCB clearance constraints"),
            "layout",
        )
        self.assertEqual(
            classify_phase("Export Gerber manufacturing files and BOM"),
            "verify",
        )
        # Short follow-up stays in current phase
        self.assertEqual(
            classify_phase("Yes, go ahead", current_phase="schematic"),
            "schematic",
        )
        self.assertEqual(resolve_phase("all", "Run ERC"), "all")
        self.assertEqual(resolve_phase("layout", "Run ERC"), "layout")
        with self.assertRaises(ValueError):
            resolve_phase("invalid_phase", "hello")

    def test_session_filters_tools_per_phase_in_ollama_payload(self):
        captured_payloads = []

        def _fake_http(_url, payload=None, timeout=120.0):
            captured_payloads.append(payload)
            return {
                "message": {
                    "role": "assistant",
                    "content": "Done.",
                }
            }

        with patch("kicad_mcp.ollama_chat._http_json", side_effect=_fake_http):
            session = OllamaChatSession(model="kicad-offline", phase_mode="auto", think=False)
            res_arch = session.send("Calculate an RC lowpass filter for 1 kHz")
            res_layout = session.send("Place PCB footprints and check board outline")
            session.set_phase_mode("all")
            res_all = session.send("Show everything")

        self.assertEqual(res_arch["phase"], "architect")
        self.assertLess(res_arch["active_tool_count"], res_arch["total_tool_count"])
        arch_names = {t["function"]["name"] for t in captured_payloads[0]["tools"]}
        self.assertTrue(arch_names.issubset(PHASE_SPECS["architect"].tools))
        self.assertFalse(captured_payloads[0]["think"])

        self.assertEqual(res_layout["phase"], "layout")
        layout_names = {t["function"]["name"] for t in captured_payloads[1]["tools"]}
        self.assertTrue(layout_names.issubset(PHASE_SPECS["layout"].tools))
        self.assertNotIn("add_component", layout_names)

        self.assertEqual(res_all["phase"], "all")
        self.assertEqual(res_all["active_tool_count"], res_all["total_tool_count"])


if __name__ == "__main__":
    unittest.main()
