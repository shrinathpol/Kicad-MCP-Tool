import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kicad_mcp.training import (
    _load_training_documents,
    _validate_local_model_directory,
    build_training_texts,
    discover_kicad_projects,
    download_github_reference_projects,
    extract_mcp_tool_docs,
    extract_reference_project_docs,
    extract_reference_schematic_doc,
    load_training_feedback,
    next_token_accuracy,
    split_training_documents,
)


class TrainingCorpusTests(unittest.TestCase):
    def test_validation_split_is_stable_and_keeps_each_source_in_one_partition(self):
        documents = [
            (f"guide-{index}.md", f"Reference content {index}")
            for index in range(20)
        ]
        documents.extend(
            [("guide-0.md", "Additional text from the same source")]
        )

        training, validation = split_training_documents(documents, 0.2)

        train_sources = {source for source, _ in training}
        validation_sources = {source for source, _ in validation}
        self.assertTrue(train_sources.isdisjoint(validation_sources))
        self.assertEqual(
            validation,
            split_training_documents(documents, 0.2)[1],
        )
        self.assertIn("guide-0.md", train_sources | validation_sources)

    def test_next_token_accuracy_ignores_masked_labels_and_shifts_causal_targets(self):
        accuracy = next_token_accuracy(
            [[2, 3, 5, 9, 9]],
            [[0, 2, 4, 5, -100]],
        )

        self.assertEqual(accuracy, 2 / 3)

    def test_next_token_accuracy_rejects_mismatched_prediction_shapes(self):
        with self.assertRaisesRegex(ValueError, "batch sizes"):
            next_token_accuracy([[1]], [])
        with self.assertRaisesRegex(ValueError, "sequence lengths"):
            next_token_accuracy([[1, 2]], [[1]])

    def test_training_feedback_reads_only_supported_review_record_types(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "fixed_failure.md").write_text(
                "Root cause: wrong footprint pin mapping. Corrected and checked.",
                encoding="utf-8",
            )
            (root / "not-training.bin").write_bytes(b"ignore")

            feedback = load_training_feedback(root)

        self.assertEqual(len(feedback), 1)
        self.assertIn("Corrected and checked", feedback[0][1])

    def test_training_document_loader_includes_feedback_records(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            feedback_root = Path(temp_dir)
            feedback_path = feedback_root / "failure-fix.md"
            feedback_path.write_text(
                "Observed failure and verified correction.",
                encoding="utf-8",
            )
            with patch(
                "kicad_mcp.server._load_kicad_docs_index",
                return_value=[("manual.html", "KiCad manual content.")],
            ):
                documents, _ = _load_training_documents(
                    feedback_root=feedback_root
                )

        self.assertIn(
            (str(feedback_path), "Observed failure and verified correction."),
            documents,
        )

    def test_discovers_nested_kicad_projects_but_skips_dependency_folders(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project = root / "examples" / "sensor"
            project.mkdir(parents=True)
            (project / "sensor.kicad_sch").write_text(
                "(kicad_sch)", encoding="utf-8"
            )
            dependency = root / "node_modules" / "sample"
            dependency.mkdir(parents=True)
            (dependency / "ignored.kicad_pcb").write_text(
                "(kicad_pcb)", encoding="utf-8"
            )

            projects = discover_kicad_projects(root)

            self.assertEqual(projects, [(root / "examples").resolve()])

    def test_github_discovery_downloads_and_records_only_licensed_kicad_projects(self):
        repository = {
            "full_name": "example/esp32-mini-board",
            "html_url": "https://github.com/example/esp32-mini-board",
            "license": {"spdx_id": "MIT"},
            "size": 20,
            "stargazers_count": 5,
            "archived": False,
        }
        response = Mock()
        response.__enter__ = Mock(
            return_value=Mock(
                read=Mock(
                    return_value=json.dumps({"items": [repository]}).encode("utf-8")
                )
            )
        )
        response.__exit__ = Mock(return_value=False)

        with tempfile.TemporaryDirectory() as temp_dir:
            destination_root = Path(temp_dir) / "references"

            def fake_git(command, **kwargs):
                if command[1] == "clone":
                    checkout = Path(command[-1])
                    checkout.mkdir()
                    (checkout / "board.kicad_pcb").write_text(
                        "(kicad_pcb)", encoding="utf-8"
                    )
                    (checkout / "LICENSE").write_text(
                        "MIT License", encoding="utf-8"
                    )
                    return subprocess.CompletedProcess(command, 0)
                return subprocess.CompletedProcess(
                    command, 0, stdout="0123456789abcdef\n", stderr=""
                )

            with (
                patch("kicad_mcp.training.urlopen", return_value=response),
                patch("kicad_mcp.training.subprocess.run", side_effect=fake_git),
            ):
                sources = download_github_reference_projects(
                    ["ESP32 Mini"], destination_root, max_repositories=1
                )

            downloaded = destination_root / "example-esp32-mini-board"
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0]["license_spdx_id"], "MIT")
            self.assertEqual(sources[0]["license_file"], "LICENSE")
            self.assertEqual(sources[0]["commit"], "0123456789abcdef")
            self.assertTrue((downloaded / "board.kicad_pcb").is_file())
            self.assertEqual(
                json.loads(
                    (downloaded / ".training-source.json").read_text(
                        encoding="utf-8"
                    )
                )["search_query"],
                "ESP32 Mini",
            )

    def test_github_discovery_rejects_non_allowlisted_licenses(self):
        response = Mock()
        response.__enter__ = Mock(
            return_value=Mock(
                read=Mock(
                    return_value=json.dumps(
                        {
                            "items": [
                                {
                                    "full_name": "example/unlicensed-board",
                                    "license": {"spdx_id": "NOASSERTION"},
                                    "size": 10,
                                    "archived": False,
                                }
                            ]
                        }
                    ).encode("utf-8")
                )
            )
        )
        response.__exit__ = Mock(return_value=False)
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch("kicad_mcp.training.urlopen", return_value=response),
                patch("kicad_mcp.training.subprocess.run") as git_run,
            ):
                sources = download_github_reference_projects(
                    ["ESP32 Mini"], Path(temp_dir), max_repositories=1
                )

        self.assertEqual(sources, [])
        git_run.assert_not_called()

    def test_training_texts_preserve_only_supplied_domain_documents(self):
        examples = build_training_texts(
            [("erc.html", "KiCad ERC checks schematic electrical rules.")],
            chunk_chars=100,
        )

        self.assertEqual(len(examples), 1)
        self.assertIn("KiCad 10 reference", examples[0])
        self.assertIn("erc.html", examples[0])
        self.assertIn("ERC", examples[0])

    def test_extracts_only_documented_mcp_tools(self):
        source = '''
@mcp.tool()
def run_erc(project_name: str):
    """Run KiCad schematic ERC."""
    pass

def helper():
    """Not a tool."""
    pass
'''

        references = extract_mcp_tool_docs(source)

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0][0], "run_erc.tool")
        self.assertIn("project_name", references[0][1])
        self.assertIn("schematic ERC", references[0][1])

    def test_empty_training_corpus_is_rejected(self):
        with self.assertRaises(ValueError):
            build_training_texts([])

    def test_training_includes_schematic_pcb_and_check_tools(self):
        source_path = (
            Path(__file__).parents[1] / "src" / "kicad_mcp" / "server.py"
        )
        references = extract_mcp_tool_docs(
            source_path.read_text(encoding="utf-8")
        )
        tools = {name.removesuffix(".tool") for name, _ in references}

        self.assertTrue(
            {
                "create_project",
                "add_component",
                "search_footprints",
                "place_footprint",
                "set_board_constraints",
                "run_erc",
                "run_drc",
                "search_project_documents",
                "calculate_ohms_law",
                "calculate_voltage_divider",
                "calculate_led_series_resistor",
                "calculate_rc_lowpass",
                "auto_size_board_outline",
            }.issubset(tools)
        )

    def test_training_uses_local_project_guides_when_kicad_manuals_are_absent(self):
        with patch(
            "kicad_mcp.server._load_kicad_docs_index",
            side_effect=FileNotFoundError("no installed manuals"),
        ):
            documents, installed_count = _load_training_documents()

        self.assertEqual(installed_count, 0)
        sources = {source for source, _ in documents}
        self.assertIn("KiCad design workflow", sources)
        self.assertTrue(
            any(
                "rc_filter_demo" in source.replace("\\", "/")
                for source in sources
            )
        )

    def test_validate_local_model_directory_checks_config_and_weights(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            missing = root / "does-not-exist"
            with self.assertRaises(FileNotFoundError):
                _validate_local_model_directory(str(missing))

            model_dir = root / "model"
            model_dir.mkdir()
            with self.assertRaises(ValueError):
                _validate_local_model_directory(str(model_dir))

            (model_dir / "config.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                _validate_local_model_directory(str(model_dir))

            (model_dir / "model.safetensors").write_bytes(b"weights")
            resolved = _validate_local_model_directory(str(model_dir))
            self.assertEqual(resolved, model_dir.resolve())

    def test_extract_reference_project_docs_summarizes_kicad_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_dir = Path(temp_dir) / "sample_board"
            project_dir.mkdir()
            (project_dir / "README.md").write_text(
                "# Sample ESP32 Board\nIncludes buck converter and USB-C.",
                encoding="utf-8",
            )
            (project_dir / "sample.kicad_sch").write_text(
                '(kicad_sch (version 20231120) (paper "A3")\n'
                '  (lib_symbols (symbol "Device:R"))\n'
                '  (symbol (lib_id "Device:R") (property "Reference" "R1") '
                '(property "Value" "10k") (property "Footprint" "Resistor_SMD:R_0603_1608Metric"))\n'
                '  (symbol (lib_id "power:GND") (property "Reference" "#PWR01") '
                '(property "Value" "GND"))\n'
                '  (wire (pts (xy 0 0) (xy 5 0)))\n'
                '  (label "UART_TX" (at 5 0 0))\n'
                ')\n',
                encoding="utf-8",
            )
            (project_dir / "sample.kicad_pcb").write_text(
                '(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))\n'
                '  (footprint "Resistor_SMD:R_0603_1608Metric")\n'
                ')\n',
                encoding="utf-8",
            )
            (project_dir / "sample_bom.csv").write_text(
                "Reference,Value\nR1,10k\n", encoding="utf-8"
            )

            docs = extract_reference_project_docs(project_dir)

            combined = "\n".join(text for _, text in docs)
            self.assertIn("Paper=A3", combined)
            self.assertIn("R1: 10k", combined)
            self.assertIn("power:GND", combined)
            self.assertIn("UART_TX", combined)
            self.assertIn("CopperLayers=2", combined)
            self.assertIn("Sample ESP32 Board", combined)

    def test_extract_reference_schematic_does_not_read_other_project_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_dir = Path(temp_dir) / "sample_board"
            project_dir.mkdir()
            schematic = project_dir / "sample.kicad_sch"
            schematic.write_text(
                '(kicad_sch (version 20231120) (paper "A4")\n'
                '  (symbol (lib_id "Device:C") '
                '(property "Reference" "C1") (property "Value" "100nF"))\n'
                '  (global_label "I2C_SDA" (at 5 0 0))\n'
                ')\n',
                encoding="utf-8",
            )
            (project_dir / "locked.kicad_pcb").mkdir()

            source, summary = extract_reference_schematic_doc(schematic)

            self.assertEqual(source, "sample_board/sample.kicad_sch.summary")
            self.assertIn("C1: 100nF", summary)
            self.assertIn("I2C_SDA", summary)


if __name__ == "__main__":
    unittest.main()
