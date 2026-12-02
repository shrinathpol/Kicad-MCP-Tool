from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from kicad_mcp.ipc_bridge import (
    KiCadIPCClient,
    _summarize_selection_items,
    atomic_board_commit,
    call_with_busy_retry,
    format_live_selection_context,
)
from kicad_mcp.ollama_chat import MUTATING_TOOLS, build_ollama_tool_schemas


class _FakeBusyError(RuntimeError):
    def __init__(self, code: int, msg: str = "busy") -> None:
        super().__init__(msg)
        self.code = code


class IpcBridgeTests(unittest.TestCase):
    def test_call_with_busy_retry_retries_as_busy_with_exponential_backoff(self):
        attempts = {"count": 0}
        sleeps: list[float] = []

        def _flaky():
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise _FakeBusyError(7, "AS_BUSY")
            return "ok"

        result = call_with_busy_retry(_flaky, max_retries=4, base_delay_s=0.1, sleep_fn=sleeps.append)
        self.assertEqual(result, "ok")
        self.assertEqual(attempts["count"], 3)
        self.assertEqual(sleeps, [0.1, 0.2])

    def test_call_with_busy_retry_does_not_retry_non_busy_error(self):
        sleeps: list[float] = []
        with self.assertRaises(ValueError):
            call_with_busy_retry(
                lambda: (_ for _ in ()).throw(ValueError("bad request")),
                max_retries=4,
                sleep_fn=sleeps.append,
            )
        self.assertEqual(sleeps, [])

    def test_atomic_board_commit_pushes_on_success_and_drops_on_failure(self):
        board = MagicMock()
        board.begin_commit.return_value = "commit-token"

        with atomic_board_commit(board, message="Move U2"):
            board.update_items(["U2"])

        board.begin_commit.assert_called_once()
        board.push_commit.assert_called_once_with("commit-token", message="Move U2")
        board.drop_commit.assert_not_called()

        board.reset_mock()
        board.begin_commit.return_value = "commit-token-2"
        with self.assertRaises(RuntimeError):
            with atomic_board_commit(board, message="Failing edit"):
                raise RuntimeError("boom")
        board.drop_commit.assert_called_once_with("commit-token-2")
        board.push_commit.assert_not_called()

    def test_live_selection_summary_and_prompt_context_formatting(self):
        fp = SimpleNamespace(
            reference_field=SimpleNamespace(text=SimpleNamespace(value="U2")),
            value_field=SimpleNamespace(text=SimpleNamespace(value="ESP32-WROOM-32")),
            position=SimpleNamespace(x=42_500_000, y=18_000_000),
            orientation=SimpleNamespace(degrees=90.0),
            net=None,
        )
        track = type("Track", (), {"net": SimpleNamespace(name="RF_ANT")})()
        via = type("Via", (), {"net": SimpleNamespace(name="GND")})()

        summary = _summarize_selection_items([fp, track, via], board_name="ble_speaker_20w.kicad_pcb")
        self.assertTrue(summary["connected"])
        self.assertEqual(summary["total_selected"], 3)
        self.assertEqual(summary["footprints"][0]["reference"], "U2")
        self.assertEqual(summary["footprints"][0]["x_mm"], 42.5)
        self.assertEqual(summary["nets"], ["GND", "RF_ANT"])
        self.assertEqual(summary["track_count"], 1)
        self.assertEqual(summary["via_count"], 1)

        ctx = format_live_selection_context(summary)
        self.assertIn("Live KiCad Selection (ble_speaker_20w.kicad_pcb)", ctx)
        self.assertIn("U2 (ESP32-WROOM-32)", ctx)
        self.assertIn("GND, RF_ANT", ctx)
        self.assertEqual(format_live_selection_context({"connected": False, "total_selected": 0}), "")

    def test_ipc_status_falls_back_cleanly_when_kicad_api_disabled(self):
        client = KiCadIPCClient(timeout_ms=200)
        with patch.object(client, "_connect_locked", side_effect=ConnectionError("Connection refused")):
            status = client.get_status(timeout_ms=200)
        self.assertFalse(status["connected"])
        self.assertEqual(status["backend_mode"], "headless_file_fallback")
        self.assertIn("Enable KiCad API", status["hint"])

    def test_move_footprint_live_commits_atomically(self):
        fp = SimpleNamespace(
            reference_field=SimpleNamespace(text=SimpleNamespace(value="U2")),
            position=None,
            orientation=None,
        )
        board = MagicMock()
        board.name = "demo.kicad_pcb"
        board.get_footprints.return_value = [fp]
        board.begin_commit.return_value = "c1"

        fake_kicad = MagicMock()
        fake_kicad.get_board.return_value = board

        client = KiCadIPCClient()
        with patch.object(client, "_connect_locked", return_value=fake_kicad):
            res = client.move_footprint_live("U2", 50.0, 35.0, rotation_degrees=90.0)

        self.assertTrue(res["connected"])
        self.assertEqual(res["reference"], "U2")
        board.update_items.assert_called_once_with([fp])
        board.push_commit.assert_called_once()

    def test_ipc_tools_registered_in_mcp_and_mutating_guard(self):
        names = {item["function"]["name"] for item in build_ollama_tool_schemas()}
        self.assertTrue(
            {
                "get_kicad_ipc_status",
                "get_live_selection",
                "get_live_board_summary",
                "refill_live_zones",
                "move_footprint_live",
            }.issubset(names)
        )
        self.assertIn("move_footprint_live", MUTATING_TOOLS)
        self.assertIn("refill_live_zones", MUTATING_TOOLS)


if __name__ == "__main__":
    unittest.main()
