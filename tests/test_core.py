import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kicad_mcp.core import compliance_questions, empty_board_text, project_path


class CoreTests(unittest.TestCase):
    def test_project_path_rejects_traversal_and_invalid_names(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name in ("..", "../outside", "with space", "x" * 65):
                with self.subTest(name=name):
                    with self.assertRaises(ValueError):
                        project_path(name, root)
            self.assertEqual(project_path("board_1", root), root.resolve() / "board_1")

    def test_project_path_rejects_symlinked_project_directories(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "existing"
            target.mkdir()
            link = root / "linked"
            try:
                link.symlink_to(target, target_is_directory=True)
            except OSError:
                self.skipTest("Directory symlinks are unavailable in this environment.")
            with self.assertRaises(ValueError):
                project_path("linked", root)

    def test_empty_board_enforces_physical_dimension_bounds(self):
        board = empty_board_text(45, 30)
        self.assertIn('(layer "Edge.Cuts")', board)
        self.assertIn("(end 145 130)", board)
        self.assertTrue(board.isascii())
        self.assertEqual(board.count("("), board.count(")"))
        with self.assertRaises(ValueError):
            empty_board_text(10, 30)

    def test_empty_board_supports_single_sided_and_multilayer_stacks(self):
        single_sided = empty_board_text(copper_layers=1)
        self.assertIn('(0 "F.Cu" signal)', single_sided)
        self.assertIn('(31 "B.Cu" signal)', single_sided)
        self.assertNotIn("In1.Cu", single_sided)

        four_layer = empty_board_text(copper_layers=4)
        self.assertIn('(1 "In1.Cu" signal)', four_layer)
        self.assertIn('(2 "In2.Cu" signal)', four_layer)

        thirty_two_layer = empty_board_text(copper_layers=32)
        self.assertIn('(30 "In30.Cu" signal)', thirty_two_layer)

        for invalid_count in (0, 3, 34, True):
            with self.subTest(copper_layers=invalid_count):
                with self.assertRaises(ValueError):
                    empty_board_text(copper_layers=invalid_count)

    def test_compliance_review_requests_context_instead_of_assuming(self):
        result = compliance_questions()
        self.assertEqual(result["status"], "needs_user_input")
        self.assertEqual(len(result["questions_for_user"]), 2)
        self.assertFalse(result["review_completed"])
        self.assertTrue(result["emc_advisory_checklist"])
        self.assertTrue(
            all(
                item["status"] == "not_assessed"
                for item in result["emc_advisory_checklist"]
            )
        )

        specified = compliance_questions(["EU"], ["IEC 62368-1"])
        self.assertEqual(specified["status"], "advisory_only")
        self.assertEqual(specified["target_markets"], ["EU"])


if __name__ == "__main__":
    unittest.main()
