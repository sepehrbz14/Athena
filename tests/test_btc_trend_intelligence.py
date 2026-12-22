import csv
import datetime as dt
import math
import hashlib
import json
import unittest
from pathlib import Path

from crypto_bot.intelligence import TrendConfig, TrendDetector, TrendState
from crypto_bot.models import Candle
from tools.run_btc_trend_research import (
    CLASSES,
    classification_metrics,
    feature_at,
    fit_multinomial_logistic,
    future_label,
    predict_multinomial,
)


def candles(prices, *, start=None):
    start = start or dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc)
    return [Candle(start + dt.timedelta(minutes=15 * index), price, price * 1.001,
                   price * 0.999, price, 1.0) for index, price in enumerate(prices)]


def trend_prices(count, rate):
    values = [100.0]
    for _ in range(count - 1):
        values.append(values[-1] * math.exp(rate))
    return values


class BTCTrendIntelligenceTests(unittest.TestCase):
    def test_bull_bear_sideways_and_ambiguous_transition_are_distinct(self):
        detector = TrendDetector()
        bull = detector.predict(candles(trend_prices(3000, 0.001)))
        bear = detector.predict(candles(trend_prices(3000, -0.001)))
        sideways = detector.predict(candles([100.0] * 3000))
        turning_prices = trend_prices(2501, 0.001)
        for _ in range(499):
            turning_prices.append(turning_prices[-1] * math.exp(-0.001))
        transition = detector.predict(candles(turning_prices))
        self.assertEqual(bull.state, TrendState.BULL)
        self.assertEqual(bear.state, TrendState.BEAR)
        self.assertEqual(sideways.state, TrendState.SIDEWAYS)
        self.assertEqual(transition.state, TrendState.TRANSITION)

    def test_availability_strength_persistence_and_deterioration_contract(self):
        result = TrendDetector().predict(candles(trend_prices(3000, 0.001)))
        self.assertEqual(result.available_at, result.as_of + dt.timedelta(minutes=15))
        self.assertGreater(result.trend_strength, 0.0)
        self.assertEqual(result.persistence, 1.0)
        self.assertIsNotNone(result.deterioration_score)
        self.assertTrue(0 <= result.deterioration_score <= 1)
        self.assertTrue(0 <= result.uncertainty <= 1)
        self.assertIn("not a calibrated probability", result.uncertainty_semantics)

    def test_features_at_fixed_origin_ignore_appended_future_candles(self):
        series = candles(trend_prices(3010, 0.0002))
        origin = 2990
        before = feature_at(series, origin)
        future = series + candles(trend_prices(5, -0.02), start=series[-1].timestamp + dt.timedelta(minutes=15))
        after = feature_at(future, origin)
        self.assertEqual(before, after)

    def test_feature_and_target_windows_use_expected_origin_and_target_bounds(self):
        series = candles(trend_prices(3000, 0.0005))
        feature = feature_at(series, 2880)
        self.assertEqual(feature.as_of, series[2880].timestamp)
        self.assertEqual(feature.available_at, series[2880].timestamp + dt.timedelta(minutes=15))
        self.assertEqual(future_label([c.close for c in series], 2880, 1), "bull")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            future_label([c.close for c in series], 2904, 1)

    def test_rejects_insufficient_duplicate_unordered_gapped_and_non_utc_inputs(self):
        short_cfg = TrendConfig(short_window_bars=24, long_window_bars=96)
        detector = TrendDetector(short_cfg)
        source = candles(trend_prices(97, 0.0002))
        with self.assertRaisesRegex(ValueError, "insufficient"):
            detector.predict(source[:-1])
        with self.assertRaisesRegex(ValueError, "ordered"):
            detector.predict(source[:96] + [source[95]])
        with self.assertRaisesRegex(ValueError, "ordered"):
            detector.predict([source[0], source[2], *source[3:]])
        invalid = list(source)
        invalid[10] = Candle(invalid[10].timestamp + dt.timedelta(minutes=1), 100, 101, 99, 100)
        with self.assertRaisesRegex(ValueError, "aligned"):
            detector.predict(invalid)
        non_utc = list(source)
        non_utc[10] = Candle(non_utc[10].timestamp.astimezone(dt.timezone(dt.timedelta(hours=1))), 100, 101, 99, 100)
        with self.assertRaisesRegex(ValueError, "UTC"):
            detector.predict(non_utc)

    def test_non_finite_features_and_invalid_configuration_are_rejected(self):
        source = candles(trend_prices(97, 0.0002))
        invalid = list(source)
        invalid[20] = Candle(invalid[20].timestamp, float("nan"), 101, 99, 100)
        with self.assertRaisesRegex(ValueError, "finite"):
            TrendDetector(TrendConfig(short_window_bars=24, long_window_bars=96)).predict(invalid)
        with self.assertRaisesRegex(ValueError, "invalid trend window"):
            TrendDetector(TrendConfig(short_window_bars=96, long_window_bars=96))

    def test_identical_inputs_produce_deterministic_outputs(self):
        series = candles(trend_prices(3000, 0.0002))
        detector = TrendDetector()
        self.assertEqual(detector.predict(series), detector.predict(series))

    def test_multinomial_model_is_deterministic_and_outputs_normalized_probabilities(self):
        values = []
        labels = []
        for label, center in (("bear", -1.0), ("sideways", 0.0), ("bull", 1.0)):
            for index in range(60):
                values.append([center + (index % 5) * 0.001, (index % 7) * 0.01])
                labels.append(label)
        first = fit_multinomial_logistic(values, labels)
        second = fit_multinomial_logistic(values, labels)
        self.assertIsNotNone(first)
        self.assertTrue(first["converged"])
        self.assertEqual(first, second)
        probabilities = predict_multinomial(first, [0.9, 0.01])
        self.assertEqual(len(probabilities), len(CLASSES))
        self.assertAlmostEqual(sum(probabilities), 1.0)
        self.assertEqual(max(range(3), key=probabilities.__getitem__), CLASSES.index("bull"))

    def test_insufficient_model_class_support_returns_unavailable(self):
        values = [[float(index)] for index in range(100)]
        labels = ["bull"] * 49 + ["bear"] * 51
        self.assertIsNone(fit_multinomial_logistic(values, labels))

    def test_empty_groups_are_explicit_and_metrics_are_unavailable(self):
        result = classification_metrics([], [])
        self.assertEqual(result["n"], 0)
        self.assertIsNone(result["brier"])
        self.assertEqual(result["class_counts"], {label: 0 for label in CLASSES})

    def test_published_research_artifacts_match_manifest_and_report(self):
        root = Path(__file__).resolve().parents[1]
        package = root / "reports" / "btc_trend_research_20261222"
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        report = (package / "research_report.md").read_text(encoding="utf-8")
        for name, commitment in manifest["outputs"].items():
            path = package / name
            data = path.read_bytes()
            self.assertNotIn(b"\r\n", data, f"non-LF artifact serialization: {name}")
            self.assertEqual(hashlib.sha256(data).hexdigest(), commitment["sha256"], name)
            self.assertEqual(len(data), commitment["bytes"], name)
        with (package / "prediction_metrics.csv").open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            fmt = lambda value, digits: "n/a" if value == "" else format(float(value), f".{digits}f")
            expected = (f"| {row['horizon_days']}d | {row['model']} | {row['n']} | "
                        f"{fmt(row['accuracy'], 3)} | {fmt(row['balanced_accuracy'], 3)} | "
                        f"{fmt(row['macro_f1'], 3)} | {fmt(row['brier'], 4)} | "
                        f"{fmt(row['log_loss'], 4)} | {fmt(row['ece'], 3)} |")
            self.assertIn(expected, report)


if __name__ == "__main__":
    unittest.main()
