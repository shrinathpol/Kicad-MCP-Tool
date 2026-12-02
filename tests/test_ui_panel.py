import importlib.util
import tempfile
import unittest
from pathlib import Path

from kicad_mcp.setup_check import discover_projects, run_setup_diagnostics
from kicad_mcp.ui_panel import (
    compute_dock_geometry,
    format_tool_preview,
    is_mutating_tool,
    parse_kicad_running_from_tasklist,
    read_activity_events,
)


def _load_plugin_module():
    plugin_path = (
        Path(__file__).parents[1]
        / "kicad_plugin"
        / "kicad_mcp_assistant_plugin.py"
    )
    spec = importlib.util.spec_from_file_location(
        "kicad_mcp_assistant_plugin", plugin_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UiPanelTests(unittest.TestCase):
    def test_is_mutating_tool_distinguishes_reads_from_edits(self):
        self.assertTrue(is_mutating_tool("create_project"))
        self.assertTrue(is_mutating_tool("place_footprint"))
        self.assertTrue(is_mutating_tool("auto_size_board_outline"))
        self.assertFalse(is_mutating_tool("get_kicad_status"))
        self.assertFalse(is_mutating_tool("run_drc"))

    def test_format_tool_preview_includes_impact_and_arguments(self):
        preview = format_tool_preview(
            "create_project", {"project_name": "sensor_node"}
        )
        self.assertIn("Tool: create_project", preview)
        self.assertIn("Modifies project files", preview)
        self.assertIn("sensor_node", preview)

    def test_plugin_derives_workspace_and_launch_command(self):
        plugin = _load_plugin_module()
        with tempfile.TemporaryDirectory() as temp_dir:
            board_file = (
                Path(temp_dir) / "my_board" / "my_board.kicad_pcb"
            )
            workspace, project = plugin.derive_project_context(str(board_file))
            self.assertEqual(workspace, str(Path(temp_dir).resolve()))
            self.assertEqual(project, "my_board")

            command = plugin.build_launch_command(str(board_file))
            self.assertIn("kicad_mcp.ui_panel", command)
            self.assertIn("--workspace", command)
            self.assertIn("--project", command)
            self.assertIn("my_board", command)

    def test_read_activity_events_tracks_incremental_jsonl_offset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_file = Path(temp_dir) / ".kicad_mcp_activity.jsonl"
            events, offset = read_activity_events(log_file, 0)
            self.assertEqual(events, [])
            self.assertEqual(offset, 0)

            log_file.write_text(
                '{"step": "add_component", "detail": "U1 LM2596S-3.3"}\n',
                encoding="utf-8",
            )
            events, offset = read_activity_events(log_file, offset)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["step"], "add_component")

            with log_file.open("a", encoding="utf-8") as handle:
                handle.write('{"step": "run_erc", "detail": "0 errors"}\n')
            events, offset = read_activity_events(log_file, offset)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["step"], "run_erc")

    def test_compute_dock_geometry_docks_bottom_right(self):
        self.assertEqual(
            compute_dock_geometry(1920, 1080, 68, 68, margin_x=28, margin_y=96),
            "68x68+1824+916",
        )

    def test_parse_kicad_running_from_tasklist_detects_kicad_processes(self):
        self.assertTrue(
            parse_kicad_running_from_tasklist('"eeschema.exe","1234","Console","1","50,000 K"')
        )
        self.assertTrue(
            parse_kicad_running_from_tasklist('"pcbnew.exe","5678","Console","1","80,000 K"')
        )
        self.assertFalse(
            parse_kicad_running_from_tasklist('"notepad.exe","9999","Console","1","10,000 K"')
        )

    def test_discover_projects_and_setup_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            p1 = ws / "amp_board"
            p1.mkdir()
            (p1 / "amp_board.kicad_pro").write_text("{}", encoding="utf-8")
            (ws / "not_a_project").mkdir()
            self.assertEqual(discover_projects(ws), ["amp_board"])

        report = run_setup_diagnostics()
        check_ids = {c["id"] for c in report["checks"]}
        self.assertTrue({"kicad_cli", "ngspice", "kicad_ipc", "ollama"}.issubset(check_ids))


if __name__ == "__main__":
    unittest.main()
