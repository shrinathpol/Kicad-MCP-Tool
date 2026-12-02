import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kicad_mcp.server import (
    _find_kicad_cli,
    _find_kicad_python,
    _save_schematic,
    _validate_reference,
    add_component,
    add_net_label,
    attach_power_symbol,
    auto_fix_schematic,
    auto_size_board_outline,
    check_schematic_rules,
    connect_component_pins,
    create_project,
    place_footprint,
    search_footprints,
    set_board_constraints,
    search_kicad_docs,
    search_project_documents,
)


class SaveSchematicTests(unittest.TestCase):
    def test_save_schematic_uses_output_project_name_in_instances(self):
        class Schematic:
            def save(self, path):
                Path(path).write_text(
                    '(kicad_sch (generator "eeschema") '
                    '(symbol (instances (project "simple_circuit" '
                    '(path "/" (reference "R1")))))',
                    encoding="utf-8",
                )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "named_project.kicad_sch"
            _save_schematic(Schematic(), path)
            content = path.read_text(encoding="utf-8")

        self.assertIn('(project "named_project"', content)
        self.assertNotIn('(project "simple_circuit"', content)
        self.assertIn('(generator "kicad-mcp")', content)


class KiCadDiscoveryTests(unittest.TestCase):
    def test_discovers_cli_and_python_from_configured_install_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            install_dir = Path(temp_dir)
            bin_dir = install_dir / "bin"
            bin_dir.mkdir()
            cli = bin_dir / "kicad-cli.exe"
            python = bin_dir / "python.exe"
            cli.touch()
            python.touch()

            with patch.dict(
                os.environ,
                {"KICAD_INSTALL_DIR": str(install_dir)},
                clear=True,
            ), patch("kicad_mcp.server.shutil.which", return_value=None):
                self.assertEqual(_find_kicad_cli(), str(cli.resolve()))
                self.assertEqual(_find_kicad_python(), str(python.resolve()))

    def test_explicit_cli_path_must_exist(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_cli = Path(temp_dir) / "missing-kicad-cli.exe"
            with patch.dict(os.environ, {"KICAD_CLI": str(missing_cli)}, clear=True):
                with self.assertRaises(FileNotFoundError):
                    _find_kicad_cli()


class BoardOutlineSizingTests(unittest.TestCase):
    def test_auto_size_calls_kicad_bridge_for_existing_board(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "outline_test"
            project.mkdir()
            board = project / "outline_test.kicad_pcb"
            board.touch()
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}, clear=True
            ), patch(
                "kicad_mcp.server._run_pcbnew",
                return_value={"width_mm": 30.0, "height_mm": 22.0},
            ) as run_pcbnew:
                result = auto_size_board_outline("outline_test", margin_mm=3)

        self.assertEqual(result["width_mm"], 30.0)
        request = run_pcbnew.call_args.args[0]
        self.assertEqual(request["operation"], "auto_size_board_outline")
        self.assertEqual(request["margin_mm"], 3)

    def test_auto_size_rejects_unreasonable_margin(self):
        with self.assertRaises(ValueError):
            auto_size_board_outline("outline_test", margin_mm=0)


class FootprintPlacementTests(unittest.TestCase):
    def test_place_footprint_accepts_45_degree_rotation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "rotation_test"
            project.mkdir()
            (project / "rotation_test.kicad_pcb").touch()
            library_root = Path(temp_dir) / "footprints"
            (library_root / "Resistor_SMD.pretty").mkdir(parents=True)
            component = {
                "footprint": "Resistor_SMD:R_0603_1608Metric",
                "value": "1k",
                "nets": {},
            }
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}, clear=True
            ), patch(
                "kicad_mcp.server._schematic_netlist",
                return_value={"R1": component},
            ), patch(
                "kicad_mcp.server._kicad_footprint_roots",
                return_value=[library_root],
            ), patch(
                "kicad_mcp.server._run_pcbnew",
                return_value={"reference": "R1"},
            ) as run_pcbnew:
                place_footprint(
                    "rotation_test",
                    "Resistor_SMD:R_0603_1608Metric",
                    "R1",
                    10,
                    20,
                    rotation_degrees=45,
                )

        request = run_pcbnew.call_args.args[0]
        self.assertEqual(request["rotation_degrees"], 45)


class OfflineKiCadDocsTests(unittest.TestCase):
    def test_search_reads_local_docs_and_ignores_html_scripts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            docs = Path(temp_dir)
            (docs / "pcb.html").write_text(
                "<html><script>hidden footprint api</script>"
                "<body>KiCad footprint API reference.</body></html>",
                encoding="utf-8",
            )
            (docs / "unrelated.md").write_text(
                "Power supply design notes.", encoding="utf-8"
            )

            with patch.dict(os.environ, {"KICAD_DOC_ROOT": str(docs)}, clear=True):
                with patch("kicad_mcp.server._DOCS_INDEX", None):
                    result = search_kicad_docs("footprint API")

        self.assertTrue(result["local_only"])
        self.assertEqual(len(result["documents"]), 1)
        document = result["documents"][0]
        self.assertEqual(Path(document["document"]).name, "pcb.html")
        self.assertEqual(document["matched_terms"], ["footprint", "api"])
        self.assertNotIn("hidden", document["snippet"])


class ProjectDocumentSearchTests(unittest.TestCase):
    def test_search_reads_supplied_project_datasheet_without_network(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "filter"
            documents = project / "documents"
            documents.mkdir(parents=True)
            (documents / "regulator.txt").write_text(
                "The regulator maximum input voltage is 12 V.",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}, clear=True
            ):
                result = search_project_documents(
                    "filter", "regulator maximum input voltage"
                )

        self.assertTrue(result["local_only"])
        self.assertEqual(len(result["documents"]), 1)
        document = result["documents"][0]
        self.assertEqual(Path(document["document"]).name, "regulator.txt")
        self.assertIn("12 V", document["snippet"])


class FootprintSearchTests(unittest.TestCase):
    def test_search_returns_kicad_library_footprint_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            library = Path(temp_dir) / "Resistor_SMD.pretty"
            library.mkdir()
            (library / "R_0805_2012Metric.kicad_mod").touch()
            (library / "R_0603_1608Metric.kicad_mod").touch()

            with patch.dict(
                os.environ, {"KICAD_FOOTPRINT_ROOT": temp_dir}, clear=True
            ):
                result = search_footprints("0805")

        self.assertEqual(
            result["footprints"],
            ["Resistor_SMD:R_0805_2012Metric"],
        )
        self.assertFalse(result["truncated"])


class BoardConstraintTests(unittest.TestCase):
    def test_sets_drc_minima_from_explicit_manufacturer_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "controller"
            project.mkdir()
            settings_path = project / "controller.kicad_pro"
            settings_path.write_text('{"existing": {"keep": true}}', encoding="utf-8")
            (project / "controller.kicad_sch").touch()
            (project / "controller.kicad_pcb").touch()

            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}, clear=True
            ):
                result = set_board_constraints(
                    "controller", 0.15, 0.15, 0.45, 0.2, 0.3
                )
                settings = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(settings["existing"], {"keep": True})
        self.assertEqual(
            settings["board"]["design_settings"]["rules"]["min_clearance"],
            0.15,
        )
        self.assertEqual(
            settings["net_settings"]["classes"][0]["track_width"],
            0.15,
        )
        self.assertIn("not inferred as", result["note"])

    def test_rejects_nonpositive_manufacturer_limits(self):
        with self.assertRaises(ValueError):
            set_board_constraints("controller", 0, 0.15, 0.45, 0.2, 0.3)

    def test_validate_reference_allows_virtual_power_flags(self):
        _validate_reference("#FLG01")
        _validate_reference("#PWR01")
        _validate_reference("U1")
        with self.assertRaises(ValueError):
            _validate_reference("BAD REF!")

    def test_connect_component_pins_uses_orthogonal_wires_and_attach_power_symbol(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}
            ):
                create_project("wire_test")
                add_component("wire_test", "Device:R", "R1", "10k", 40, 40)
                add_component("wire_test", "Device:R", "R2", "10k", 65, 55)
                wire_res = connect_component_pins("wire_test", "R1", "2", "R2", "1")
                self.assertEqual(wire_res["routing"], "orthogonal_90deg")
                pwr_res = attach_power_symbol("wire_test", "R2", "2", "power:GND")
                self.assertEqual(pwr_res["reference"], "#PWR01")
                self.assertEqual(pwr_res["power_symbol"], "power:GND")

                import kicad_sch_api as ksa

                sch = ksa.load_schematic(wire_res["schematic_file"])
                self.assertGreaterEqual(len(list(sch.wires)), 1)
                for wire in sch.wires:
                    pts = list(wire.points)
                    for p1, p2 in zip(pts, pts[1:]):
                        dx = abs(p1.x - p2.x)
                        dy = abs(p1.y - p2.y)
                        self.assertTrue(dx < 1e-4 or dy < 1e-4)
                self.assertTrue(
                    any(c.reference == "#PWR01" and c.lib_id == "power:GND" for c in sch.components)
                )
                dup_res = attach_power_symbol("wire_test", "R2", "2", "power:GND", offset_x_mm=2.54)
                self.assertEqual(dup_res["reference"], "#PWR01")
                self.assertEqual(dup_res["reused_existing"], "true")
                sch_after = ksa.load_schematic(wire_res["schematic_file"])
                self.assertEqual(
                    sum(1 for c in sch_after.components if c.lib_id == "power:GND"),
                    1,
                )

    def test_check_schematic_rules_flags_plain_power_labels_and_overlaps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}
            ):
                create_project("rules_test")
                add_component("rules_test", "Device:R", "R1", "10k", 40, 40)
                add_component("rules_test", "Device:R", "R2", "10k", 65, 55)
                connect_component_pins("rules_test", "R1", "2", "R2", "1")
                attach_power_symbol("rules_test", "R2", "2", "power:GND", 0.0, 2.54)

                clean = check_schematic_rules("rules_test")
                self.assertTrue(clean["passed"])
                self.assertEqual(clean["violation_count"], 0)

                add_net_label("rules_test", "GND", 50, 50)
                add_component("rules_test", "Device:R", "R3", "10k", 41, 41)
                flagged = check_schematic_rules("rules_test")
                self.assertFalse(flagged["passed"])
                rules_hit = {v["rule"] for v in flagged["violations"]}
                self.assertIn("plain_text_power_label", rules_hit)
                self.assertIn("overlapping_components", rules_hit)

    def test_auto_fix_schematic_repairs_diagonal_and_duplicate_wires(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(
                os.environ, {"KICAD_MCP_WORKSPACE": temp_dir}
            ):
                create_project("autofix_test")
                add_component("autofix_test", "Device:R", "R1", "10k", 40, 40)
                sch_path = Path(temp_dir) / "autofix_test" / "autofix_test.kicad_sch"

                import kicad_sch_api as ksa

                sch = ksa.load_schematic(str(sch_path))
                sch.wires.add(start=(50.8, 50.8), end=(60.96, 60.96), stroke_width=0.25)
                sch.wires.add(start=(70.0, 50.8), end=(80.0, 50.8), stroke_width=0.0)
                sch.wires.add(start=(70.0, 50.8), end=(80.0, 50.8), stroke_width=0.0)
                sch.save(str(sch_path))

                with patch("kicad_mcp.server.run_erc") as mock_erc:
                    mock_erc.side_effect = lambda name: {
                        "success": True,
                        "schematic_rule_checks": check_schematic_rules(name),
                    }
                    fixed = auto_fix_schematic("autofix_test")

                self.assertEqual(fixed["fixes_applied"]["diagonal_wires_orthogonalized"], 1)
                self.assertEqual(fixed["fixes_applied"]["duplicate_wires_removed"], 1)
                self.assertTrue(fixed["schematic_rule_checks"]["passed"])


if __name__ == "__main__":
    unittest.main()
