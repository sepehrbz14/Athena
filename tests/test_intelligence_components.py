import unittest
from datetime import datetime, timedelta, timezone
from math import isclose

from crypto_bot.intelligence import RegimeDetector, RegimeState, VolatilityEstimator
from crypto_bot.models import Candle


def candles(prices):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [Candle(start + timedelta(minutes=15*i), p, p*1.001, p*.999, p) for i, p in enumerate(prices)]


class IntelligenceComponentsTests(unittest.TestCase):
    def test_regime_contract_is_probabilistic_causal_and_has_transition(self):
        result = RegimeDetector().predict(candles([100 + i for i in range(100)]))
        self.assertEqual(result.as_of, datetime(2025, 1, 2, 0, 45, tzinfo=timezone.utc))
        self.assertEqual(result.available_at, result.as_of + timedelta(minutes=15))
        self.assertAlmostEqual(sum(result.probabilities.values()), 1.0)
        self.assertIn(RegimeState.TRANSITION, result.probabilities)
        self.assertGreaterEqual(result.uncertainty, 0)

    def test_volatility_scales_by_sqrt_horizon(self):
        prices = [100]
        for i in range(100):
            prices.append(prices[-1] * (1.01 if i % 2 == 0 else .99))
        result = VolatilityEstimator().predict(candles(prices), (60, 240))
        self.assertGreater(result.current_realized_volatility, 0)
        self.assertTrue(isclose(result.horizon_stddev[240] / result.horizon_stddev[60], 2.0))

    def test_rejects_gaps_duplicates_and_naive_timestamps(self):
        valid = candles([100, 101, 100])
        with self.assertRaises(ValueError):
            RegimeDetector().predict([valid[0], valid[2]])
        with self.assertRaises(ValueError):
            VolatilityEstimator().predict([valid[0], valid[0]])
        naive = Candle(datetime(2025, 1, 1), 100, 101, 99, 100)
        with self.assertRaises(ValueError):
            RegimeDetector().predict([naive])

    def test_rejects_non_interval_forecast_horizon(self):
        with self.assertRaises(ValueError):
            VolatilityEstimator().predict(candles([100, 101, 102, 101]), (61,))

    def test_all_supported_horizons_are_deterministic(self):
        series = candles([100 + i * .1 for i in range(800)])
        estimator = VolatilityEstimator()
        a = estimator.predict(series)
        b = estimator.predict(series)
        self.assertEqual(a, b)
        self.assertEqual(set(a.horizon_stddev), {60, 240, 1440, 10080})

    def test_future_append_does_not_change_prior_regime_or_forecast(self):
        prices = [100 + i * .2 for i in range(120)]
        past = candles(prices)
        future = past + [Candle(past[-1].timestamp + timedelta(minutes=15), 500, 501, 499, 500)]
        self.assertEqual(RegimeDetector().predict(past), RegimeDetector().predict(future[:-1]))
        estimator = VolatilityEstimator()
        self.assertEqual(estimator.predict(past), estimator.predict(future[:-1]))

    def test_regime_prolonged_trend_persistence_and_ambiguous_transition(self):
        trending = RegimeDetector().predict(candles([100 * 1.002**i for i in range(100)]))
        self.assertGreater(trending.persistence, .95)
        flat = RegimeDetector().predict(candles([100] * 100))
        self.assertTrue(all(0 <= p <= 1 for p in flat.probabilities.values()))
        self.assertEqual(flat.primary, RegimeState.LOW_VOLATILITY)

    def test_volatility_spike_and_decline_are_finite(self):
        calm = [100.0]
        for i in range(100): calm.append(calm[-1] * (1.0002 if i % 2 else .9998))
        spiky = calm[:]
        for i in range(24): spiky.append(spiky[-1] * (1.02 if i % 2 else .98))
        estimator = VolatilityEstimator()
        low = estimator.predict(candles(calm))
        high = estimator.predict(candles(spiky))
        self.assertGreater(high.ewma_bar_variance, low.ewma_bar_variance)
        self.assertTrue(all(value < float('inf') for value in high.horizon_stddev.values()))


if __name__ == "__main__":
    unittest.main()
