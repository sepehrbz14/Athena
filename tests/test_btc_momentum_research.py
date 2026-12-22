import unittest
import csv
import hashlib
import json
from pathlib import Path

from tools.run_btc_momentum_research import condition, future_window, metrics


class BTCMomentumResearchTests(unittest.TestCase):
    def test_future_window_starts_after_origin_and_ends_at_hth_future_return(self):
        values, end = future_window([0.0, 0.1, 0.2, 0.3, 0.4], 1, 3)
        self.assertEqual(values, [0.2, 0.3, 0.4])
        self.assertEqual(end, 4)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            future_window([0.0, 0.1], 1, 1)

    def test_descriptive_condition_boundaries_are_origin_local(self):
        class Item:
            def __init__(self, z, efficiency):
                self.normalized_momentum = z
                self.directional_efficiency = efficiency

        self.assertEqual(condition({2880: Item(0.5, 0.2)}), "bull")
        self.assertEqual(condition({2880: Item(-0.5, 0.2)}), "bear")
        self.assertEqual(condition({2880: Item(0.5, 0.2 - 1e-8)}), "range")
        self.assertEqual(condition({2880: Item(0.8, 0.1)}), "mixed")

    def test_empty_groups_and_abstentions_are_explicit(self):
        empty = metrics([])
        self.assertEqual(empty["n"], 0)
        self.assertIsNone(empty["balanced_accuracy"])
        result = metrics([
            {"actual": 1, "predicted": None, "probability_positive": None},
            {"actual": 0, "predicted": 0, "probability_positive": None},
            {"actual": 1, "predicted": 1, "probability_positive": None},
        ])
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["scored_n"], 2)
        self.assertAlmostEqual(result["coverage"], 2 / 3)

    def test_committed_research_artifacts_match_their_manifest_and_report(self):
        root = Path(__file__).resolve().parents[1] / "reports" / "btc_momentum_research_artifacts"
        manifest_path = root / "manifest.json"
        self.assertTrue(manifest_path.exists(), "generated research artifact package must be committed")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        repo = Path(__file__).resolve().parents[1]
        for field, path in (("runner_sha256", repo / "tools" / "run_btc_momentum_research.py"),
                            ("methodology_sha256", repo / "reports" / "btc_momentum_research_methodology.md")):
            canonical_text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
            self.assertEqual(hashlib.sha256(canonical_text.encode("utf-8")).hexdigest(), manifest[field])
        commitments = json.loads((root / "sha256.json").read_text(encoding="utf-8"))
        for name, expected in commitments.items():
            digest = hashlib.sha256((root / name).read_bytes()).hexdigest()
            self.assertEqual(digest, expected, name)
        with (root / "forecasts.csv").open(encoding="utf-8", newline="") as stream:
            forecasts = sum(1 for _ in csv.DictReader(stream))
        self.assertEqual(forecasts, manifest["output_rows"])
        report = (root / "research_report.md").read_text(encoding="utf-8")
        self.assertIn(manifest["source_sha256"], report)
        self.assertIn("Pooled out-of-fold results", report)
        consolidated = repo / "reports" / "btc_momentum_research_report.md"
        self.assertEqual(consolidated.read_bytes(), (root / "research_report.md").read_bytes())


if __name__ == "__main__":
    unittest.main()
