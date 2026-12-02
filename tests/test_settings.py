import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kicad_mcp.ollama_chat import (
    OllamaChatSession,
    is_loopback_url,
    test_provider_connection,
)
from kicad_mcp.settings import (
    default_settings,
    get_active_provider_config,
    list_provider_choices,
    load_settings,
    mask_secret,
    remove_custom_api,
    save_settings,
    upsert_custom_api,
)


class SettingsAndMultiProviderTests(unittest.TestCase):
    def test_settings_default_offline_and_round_trip_save_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "settings.json"
            loaded = load_settings(cfg_path)
            self.assertFalse(loaded["allow_online_apis"])
            self.assertEqual(loaded["active_provider"], "ollama")
            self.assertEqual(loaded["runtime"]["num_ctx"], 4096)

            loaded["allow_online_apis"] = True
            loaded["providers"]["gemini"]["api_key"] = "AIzaSyExampleKey1234"
            loaded["connectors"]["mouser_api_key"] = "mouser-secret-key"
            save_settings(loaded, cfg_path)

            reloaded = load_settings(cfg_path)
            self.assertTrue(reloaded["allow_online_apis"])
            self.assertEqual(reloaded["providers"]["gemini"]["api_key"], "AIzaSyExampleKey1234")
            self.assertEqual(reloaded["connectors"]["mouser_api_key"], "mouser-secret-key")
            self.assertEqual(mask_secret("AIzaSyExampleKey1234"), "AIza...1234")
            self.assertEqual(mask_secret(""), "(not set)")

    def test_custom_api_upsert_activate_and_remove(self):
        cfg = default_settings()
        cfg = upsert_custom_api(
            cfg,
            name="DeepSeek Cloud",
            base_url="https://api.deepseek.com/v1",
            api_type="openai_compatible",
            api_key="sk-test-1234",
            model="deepseek-chat",
        )
        choices = dict(list_provider_choices(cfg))
        self.assertIn("custom:deepseek_cloud", choices)

        cfg["active_provider"] = "custom:deepseek_cloud"
        active = get_active_provider_config(cfg)
        self.assertEqual(active["id"], "custom:deepseek_cloud")
        self.assertEqual(active["model"], "deepseek-chat")

        cfg = remove_custom_api(cfg, "custom:deepseek_cloud")
        self.assertEqual(cfg["active_provider"], "ollama")
        self.assertEqual(cfg["custom_apis"], [])

    def test_remote_api_blocked_unless_allow_remote_enabled(self):
        self.assertTrue(is_loopback_url("http://127.0.0.1:11434"))
        self.assertFalse(is_loopback_url("https://api.openai.com/v1"))
        with self.assertRaises(ValueError):
            OllamaChatSession(
                model="gpt-4o-mini",
                host="https://api.openai.com/v1",
                api_type="openai_compatible",
                api_key="sk-test",
                allow_remote=False,
            )

    def test_openai_compatible_tool_call_round_trip(self):
        responses = iter(
            [
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_kicad_status",
                                            "arguments": "{}",
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "KiCad 10.0.8 is ready via OpenAI-compatible API.",
                            }
                        }
                    ]
                },
            ]
        )
        captured_urls = []

        def _fake_http(url, payload=None, timeout=120.0, extra_headers=None):
            captured_urls.append((url, extra_headers))
            return next(responses)

        with patch("kicad_mcp.ollama_chat._http_json", side_effect=_fake_http), patch(
            "kicad_mcp.ollama_chat.dispatch_tool_call",
            return_value={"ok": True, "result": {"kicad_cli_version": "10.0.8"}},
        ) as mock_dispatch:
            session = OllamaChatSession(
                model="gemini-2.5-flash",
                host="https://generativelanguage.googleapis.com/v1beta/openai",
                api_type="openai_compatible",
                api_key="test-key",
                provider_name="gemini",
                allow_remote=True,
            )
            result = session.send("Check KiCad status")

        mock_dispatch.assert_called_once_with("get_kicad_status", {})
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(result["api_type"], "openai_compatible")
        self.assertIn("KiCad 10.0.8", result["reply"])
        self.assertEqual(
            captured_urls[0][0],
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(captured_urls[0][1]["Authorization"], "Bearer test-key")

    def test_anthropic_tool_call_round_trip(self):
        responses = iter(
            [
                {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "get_kicad_status",
                            "input": {},
                        }
                    ]
                },
                {
                    "content": [
                        {
                            "type": "text",
                            "text": "KiCad 10.0.8 verified via Anthropic.",
                        }
                    ]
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
            session = OllamaChatSession(
                model="claude-sonnet-4-20250514",
                host="https://api.anthropic.com/v1",
                api_type="anthropic",
                api_key="sk-ant-test",
                provider_name="anthropic",
                allow_remote=True,
            )
            result = session.send("Check KiCad status")

        mock_dispatch.assert_called_once_with("get_kicad_status", {})
        self.assertEqual(result["provider"], "anthropic")
        self.assertIn("Anthropic", result["reply"])

    def test_provider_connection_check_openai_compatible(self):
        with patch(
            "kicad_mcp.ollama_chat._http_json",
            return_value={"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4.1"}]},
        ):
            res = test_provider_connection(
                api_type="openai_compatible",
                base_url="https://api.openai.com/v1",
                api_key="sk-test",
                allow_remote=True,
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["models"], ["gpt-4o-mini", "gpt-4.1"])


if __name__ == "__main__":
    unittest.main()
