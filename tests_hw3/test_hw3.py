import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.hw3.core import atomic, encoded, query, render
from src.hw3.runner import run_dir

class TableTests(unittest.TestCase):
    def test_complete_inventory_and_known_totals(self):
        data = query()
        self.assertEqual(data["row_count"], 25)
        self.assertEqual(data["by_sensitivity"],
                         {"high": 15, "medium": 8, "low": 1, "medium-high": 1})
        self.assertEqual(data["by_target"],
                         {"land_use_change": 9, "organic_input": 12, "tillage": 4})
        self.assertEqual(sum(data["by_category"].values()), 25)

    def test_filter_is_not_a_new_scientific_assessment(self):
        data = query(sensitivity_target="tillage")
        self.assertEqual(data["row_count"], 4)
        self.assertTrue(all(r["sensitivity_target"] == "tillage" for r in data["rows"]))
        all_data = query()
        self.assertEqual(all_data["by_sensitivity"]["medium-high"], 1)
        self.assertTrue(all(r["source_file"] and r["source_page"] for r in all_data["rows"]))

    def test_bad_filters_rejected(self):
        for kwargs in [{"category": "../paper"}, {"sensitivity": "highest"},
                       {"sensitivity_target": "invented"}]:
            with self.assertRaises(ValueError):
                query(**kwargs)

    def test_job_path_traversal_rejected(self):
        for value in ["../escape", "/tmp/escape", "", "a/b"]:
            with self.assertRaises(ValueError):
                run_dir(value)

    def test_repeat_does_not_duplicate_records(self):
        a, b = query(), query()
        self.assertEqual(encoded(a), encoded(b))
        self.assertEqual(render(a), render(b))
        self.assertEqual(len({r["indicator"] for r in a["rows"]}), 25)

    def test_atomic_checkpoint_roundtrip(self):
        folder = ROOT / "results/hw3/test_runs"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp) / "checkpoint.json"
            atomic(path, {"attempt": 1, "status": "retrying"})
            atomic(path, {"attempt": 2, "status": "done"})
            import json
            self.assertEqual(json.loads(path.read_text()), {"attempt": 2, "status": "done"})
            self.assertFalse(list(Path(tmp).glob("*.tmp")))

if __name__ == "__main__":
    unittest.main()
