import copy
import json
from pathlib import Path
import unittest

from draw_graph import MERMAID_SCRIPT, build_mermaid, validate_graph


DIRECTORY = Path(__file__).resolve().parent
EXAMPLE_PATH = DIRECTORY.parents[2] / "schema" / "graph.example.json"


class DrawGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))

    def test_converts_current_graph_routes_to_mermaid(self) -> None:
        mermaid = build_mermaid(self.graph)
        self.assertIn("extract_fields --> check_ei_cap", mermaid)
        self.assertIn(
            "check_ei_cap -->|over cap| prepare_review_note",
            mermaid,
        )
        self.assertRegex(
            mermaid,
            r"check_ei_cap -->\|within cap\| generated_terminal_\d+",
        )

    def test_nodes_show_titles_without_ids(self) -> None:
        mermaid = build_mermaid(self.graph)
        self.assertIn('extract_fields(["Extract EI fields"])', mermaid)
        self.assertNotIn("Extract EI fields — extract_fields", mermaid)

    def test_rejects_routes_to_missing_nodes(self) -> None:
        graph = copy.deepcopy(self.graph)
        graph["nodes"]["extract_fields"]["next"] = ["missing_node"]
        with self.assertRaisesRegex(
            ValueError,
            "targets missing node missing_node",
        ):
            validate_graph(graph)

    def test_rejects_cycles(self) -> None:
        graph = copy.deepcopy(self.graph)
        graph["nodes"]["prepare_review_note"]["next"] = [
            "check_ei_cap"
        ]
        with self.assertRaisesRegex(ValueError, "contains a cycle"):
            validate_graph(graph)

    def test_vendored_mermaid_bundle_exists(self) -> None:
        self.assertTrue(MERMAID_SCRIPT.is_file())


if __name__ == "__main__":
    unittest.main()
