import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from a11y_tree_semantic_pruner import A11yPrunerError, A11yTreePruner, prune_a11y_tree
from a11y_tree_semantic_pruner.cli import main


class TestA11yTreeSemanticPruner(unittest.TestCase):
    def _sample_tree(self):
        return {
            "role": "RootWebArea",
            "name": "Shop",
            "children": [
                {
                    "role": "generic",
                    "children": [
                        {
                            "role": "div",
                            "children": [
                                {"role": "searchbox", "name": "Search products"},
                                {"role": "button", "name": "Submit"},
                            ],
                        }
                    ],
                },
                {"role": "generic", "aria_hidden": True, "children": [{"role": "link", "name": "Ghost"}]},
                {"role": "img", "name": ""},
                {"role": "StaticText", "name": "   "},
                {"role": "button", "name": "Legacy", "disabled": True},
            ],
        }

    def test_wrapper_collapsing_and_deterministic_refs(self):
        rep1 = prune_a11y_tree(self._sample_tree())
        rep2 = prune_a11y_tree(self._sample_tree())
        self.assertEqual(rep1.rendered_text, rep2.rendered_text)
        self.assertEqual(rep1.collapsed_wrappers, 2)
        self.assertIn("e1", rep1.ref_map)
        self.assertEqual(rep1.ref_map["e1"]["name"], "Search products")
        self.assertEqual(rep1.ref_map["e2"]["role"], "button")

    def test_drops_invisible_and_decorative_nodes(self):
        rep = prune_a11y_tree(self._sample_tree())
        self.assertEqual(rep.dropped_invisible, 2)
        self.assertGreaterEqual(rep.dropped_decorative, 2)
        self.assertNotIn("Ghost", rep.rendered_text)

    def test_drop_disabled_option(self):
        rep_keep = prune_a11y_tree(self._sample_tree(), drop_disabled=False)
        rep_drop = prune_a11y_tree(self._sample_tree(), drop_disabled=True)
        self.assertIn("Legacy", rep_keep.rendered_text)
        self.assertNotIn("Legacy", rep_drop.rendered_text)
        self.assertEqual(rep_drop.dropped_disabled, 1)

    def test_token_savings_and_truncation(self):
        long_tree = {
            "role": "RootWebArea",
            "name": "Doc",
            "children": [{"role": "button", "name": "X" * 200}],
        }
        rep = A11yTreePruner(max_text_len=20).prune(long_tree)
        self.assertIn("...", rep.rendered_text)
        self.assertGreater(rep.token_savings_pct, 0.0)

    def test_invalid_inputs_raise_error(self):
        with self.assertRaises(A11yPrunerError):
            prune_a11y_tree({})
        with self.assertRaises(A11yPrunerError):
            A11yTreePruner(max_text_len=0)
        with self.assertRaises(A11yPrunerError):
            prune_a11y_tree({"role": "RootWebArea", "children": "invalid"})

    def test_cli_demo_and_input(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--demo", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertGreater(data["token_savings_pct"], 0.0)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ax.json"
            p.write_text(json.dumps(self._sample_tree()), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = main(["--input", str(p), "--drop-disabled", "--json"])
            self.assertEqual(rc2, 0)
            out2 = json.loads(buf2.getvalue())
            self.assertEqual(out2["dropped_disabled"], 1)
