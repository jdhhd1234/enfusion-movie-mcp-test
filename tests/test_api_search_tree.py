"""Test Python rendering of API inheritance trees."""

import unittest

from src.tools.python.api_search import _tree, _tree_node


class ApiSearchTreeTest(unittest.TestCase):
    def test_nodes_include_counts_target_marker_and_brief(self):
        node = {"name": "IEntity", "methods": [{}], "properties": [{}],
                "staticMethods": [{}], "protectedMethods": [{}],
                "protectedProperties": [{}], "brief": "A" * 100}
        self.assertEqual(
            _tree_node("IEntity", node),
            "IEntity (3m, 2p) — " + "A" * 57 + "...",
        )
        self.assertTrue(_tree_node("IEntity", node, True).endswith("◀ TARGET"))
        self.assertEqual(_tree_node("Unknown", None), "Unknown (?)")
        self.assertEqual(_tree_node("Unknown", None, True),
                         "Unknown (?)  ◀ TARGET")

    def test_hierarchy_indents_ancestors_and_caps_children(self):
        children = [f"Leaf{index:02d}" for index in range(22)]
        cls = {"name": "Target", "source": "enfusion", "docsUrl": "docs",
               "parents": ["Parent", "Other"], "children": children}
        chain = ["Root", "Parent", "Target"]
        nodes = {name: {"name": name} for name in chain + children}
        result = _tree(cls, {"chain": chain, "nodes": nodes})
        self.assertTrue(result.startswith("Class Hierarchy: Target\n\nRoot"))
        self.assertIn("\n└── Parent (0m, 0p)", result)
        self.assertIn("\n    └── Target (0m, 0p)  ◀ TARGET", result)
        self.assertIn("\n        ├── Leaf00 (0m, 0p)", result)
        self.assertIn("\n        └── ... and 2 more", result)
        self.assertNotIn("Leaf20", result)
        self.assertIn("Also inherits from: Other", result)
        footer = "Source: Enfusion Engine API\nDocs: docs"
        self.assertTrue(result.endswith(footer))

    def test_root_with_one_child_uses_terminal_connector(self):
        cls = {"name": "Root", "source": "arma", "parents": [],
               "children": ["Leaf"]}
        result = _tree(cls, {"chain": ["Root"], "nodes": {"Root": cls}})
        self.assertIn("\nRoot (0m, 0p)  ◀ TARGET\n└── Leaf (?)", result)
        self.assertIn("Source: Arma Reforger API", result)
