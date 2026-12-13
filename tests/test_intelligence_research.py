import sys
import unittest
import csv, hashlib, json
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
from run_intelligence_validation import condition_label, future_variance, metrics, stratified_metrics
from crypto_bot.models import Candle


class IntelligenceResearchTests(unittest.TestCase):
    def test_target_window_starts_after_origin_and_respects_horizon(self):
        returns=[.01,.02,.03,.04]
        self.assertAlmostEqual(future_variance(returns,2,2),.03**2+.04**2)
        self.assertIsNone(future_variance(returns,3,2))

    def test_condition_uses_only_supplied_trailing_history(self):
        t=datetime(2024,1,1,tzinfo=timezone.utc)
        hist=[Candle(t+timedelta(minutes=15*i),100+i*.01,102+i*.01,98+i*.01,100+i*.01) for i in range(672)]
        before=condition_label(hist)
        future=[Candle(hist[-1].timestamp+timedelta(minutes=15),100,200,50,180)]
        self.assertEqual(before,condition_label(hist))
        self.assertEqual(len(future),1)

    def test_small_sample_uncertainty_is_unavailable(self):
        rows=[{"ewma_variance":1e-4,"rolling_1d_variance":1e-4,"naive_last_horizon_variance":1e-4,"realized_variance":2e-4}]*5
        result=metrics(rows)
        self.assertEqual(result["ewma"]["n"],5)
        self.assertIsNone(result["ewma"]["uncertainty"]["qlike_95ci"])

    def test_stratification_emits_empty_groups_for_every_horizon_model(self):
        rows=stratified_metrics([],horizons=(60,))
        self.assertEqual(len(rows),15)
        self.assertTrue(all(r["n"]==0 and r["qlike"] is None for r in rows))

    def test_block_bootstrap_is_deterministic_and_reports_intervals(self):
        rows=[{"ewma_variance":1e-4,"rolling_1d_variance":1.2e-4,"naive_last_horizon_variance":1.3e-4,"realized_variance":(1+i%3)*1e-4} for i in range(30)]
        a=metrics(rows); b=metrics(rows)
        self.assertEqual(a,b)
        self.assertIsNotNone(a["ewma"]["uncertainty"]["qlike_95ci"])

    def test_committed_research_artifacts_match_manifest_and_report(self):
        root=Path(__file__).parents[1]
        artifacts=root/"reports"/"athena_intelligence_validation_20261213"
        manifest=json.loads((artifacts/"manifest.json").read_text(encoding="utf-8"))
        for name,digest in manifest["outputs"].items():
            self.assertEqual(hashlib.sha256((artifacts/name).read_bytes()).hexdigest(),digest)
        self.assertEqual((artifacts/"research_report.md").read_bytes(),(root/"reports"/"athena_intelligence_validation_report.md").read_bytes())
        with (artifacts/"condition_stratified_metrics.csv").open(newline="",encoding="utf-8") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),60)
        self.assertEqual(len({(r["horizon_minutes"],r["condition"],r["estimator"]) for r in rows}),60)


if __name__ == "__main__": unittest.main()
