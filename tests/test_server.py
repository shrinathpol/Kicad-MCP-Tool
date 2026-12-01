import tempfile
import unittest
from pathlib import Path

from kicad_mcp.server import _save_schematic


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


if __name__ == "__main__":
    unittest.main()
