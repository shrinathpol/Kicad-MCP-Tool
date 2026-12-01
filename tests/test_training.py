import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kicad_mcp.training import (
    _load_training_documents,
    _validate_local_model_directory,
    build_training_texts,
    extract_mcp_tool_docs,
    extract_reference_project_docs,
)


class TrainingCorpusTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
