import unittest
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
