import datetime as dt
import math
import unittest

from crypto_bot.intelligence import MomentumConfig, MomentumEstimator
from crypto_bot.models import Candle


def make_candles(prices, *, start=None):
    start = start or dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc)
    return [Candle(start + dt.timedelta(minutes=15 * index), price, price * 1.001,
                   price * 0.999, price, 1.0) for index, price in enumerate(prices)]


def exponential_prices(count, rate):
    values = [100.0]
    for _ in range(count - 1):
        values.append(values[-1] * math.exp(rate))
    return values


class BTCMomentumTests(unittest.TestCase):
    def test_multiple_lookback_measurements_and_availability_are_causal(self):
        series = make_candles(exponential_prices(2881, 0.0002))
        result = MomentumEstimator().measure(series)
        self.assertEqual(result.as_of, series[-1].timestamp)
        self.assertEqual(result.available_at, series[-1].timestamp + dt.timedelta(minutes=15))
        self.assertEqual(tuple(item.lookback_bars for item in result.measurements), (96, 288, 672, 1344, 2880))
        self.assertAlmostEqual(result.by_lookback()[672].cumulative_log_return, 672 * 0.0002, places=9)
        self.assertEqual(result.by_lookback()[672].directional_persistence, 1.0)
        self.assertEqual(result.multi_timeframe_agreement, 1.0)

    def test_acceleration_is_zero_for_constant_rate_and_positive_for_accelerating_path(self):
        constant = MomentumEstimator().measure(make_candles(exponential_prices(2881, 0.0002)))
        self.assertAlmostEqual(constant.acceleration, 0.0, places=9)
        prices = exponential_prices(2881, 0.0001)
        for index in range(2881 - 96, 2881):
            prices[index] *= math.exp(0.0002 * (index - (2881 - 96) + 1))
        accelerated = MomentumEstimator().measure(make_candles(prices))
        self.assertGreater(accelerated.acceleration, 0.0)

    def test_multi_timeframe_agreement_is_measured_against_seven_day_sign(self):
        # A positive 7d/30d path with only the final day falling has three of
        # four requested horizons aligned to 7d and one aligned to 1d.
        prices = exponential_prices(2881, 0.0002)
        for index in range(2881 - 96, 2881):
            prices[index] *= math.exp(-0.0005 * (index - (2881 - 96) + 1))
        result = MomentumEstimator().measure(make_candles(prices))
        self.assertGreater(result.by_lookback()[672].cumulative_log_return, 0)
        self.assertLess(result.by_lookback()[96].cumulative_log_return, 0)
        self.assertAlmostEqual(result.multi_timeframe_agreement, 0.75)

    def test_flat_and_sign_changing_prices_remain_finite(self):
        estimator = MomentumEstimator()
        flat = estimator.measure(make_candles([100.0] * 2881))
        for item in flat.measurements:
            self.assertEqual(item.normalized_momentum, 0.0)
            self.assertEqual(item.directional_efficiency, 0.0)
            self.assertEqual(item.directional_persistence, 0.5)
        oscillating = estimator.measure(make_candles([100.0 * math.exp(0.001 * math.sin(i / 5)) for i in range(2881)]))
        self.assertTrue(all(math.isfinite(value) for value in oscillating.as_dict().values()
                            if isinstance(value, (int, float))))

    def test_deterministic_for_identical_input(self):
        series = make_candles(exponential_prices(2881, -0.00015))
        estimator = MomentumEstimator()
        self.assertEqual(estimator.measure(series), estimator.measure(series))

    def test_feature_result_at_origin_does_not_depend_on_later_prices(self):
        series = make_candles(exponential_prices(3000, 0.0001))
        origin = 2890
        first = MomentumEstimator().measure(series[:origin + 1])
        altered = list(series)
        for index in range(origin + 1, len(altered)):
            row = altered[index]
            price = 100.0 * math.exp(-0.02 * (index - origin))
            altered[index] = Candle(row.timestamp, price, price * 1.001, price * 0.999, price, row.volume)
        second = MomentumEstimator().measure(altered[:origin + 1])
        self.assertEqual(first, second)

    def test_custom_lookbacks_are_supported_and_invalid_configurations_rejected(self):
        cfg = MomentumConfig(windows_bars=(96, 192, 672), acceleration_short_bars=96,
                             acceleration_long_bars=672, agreement_windows_bars=(96, 192, 672))
        result = MomentumEstimator(cfg).measure(make_candles(exponential_prices(673, 0.0001)))
        self.assertEqual(len(result.measurements), 3)
        with self.assertRaisesRegex(ValueError, "unique, positive, and increasing"):
            MomentumEstimator(MomentumConfig(windows_bars=(96, 96, 672)))
        with self.assertRaisesRegex(ValueError, "must be present"):
            MomentumEstimator(MomentumConfig(windows_bars=(96, 288), acceleration_short_bars=96,
                                             acceleration_long_bars=672))

    def test_insufficient_history_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "insufficient history"):
            MomentumEstimator().measure(make_candles([100.0] * 2880))

    def test_duplicate_unordered_non_utc_and_gapped_inputs_are_rejected(self):
        source = make_candles(exponential_prices(673, 0.0001))
        estimator = MomentumEstimator(MomentumConfig(windows_bars=(96, 288, 672),
                                                    agreement_windows_bars=(96, 288, 672)))
        with self.assertRaisesRegex(ValueError, "ordered, unique, and contiguous"):
            estimator.measure(source[:200] + [source[199], *source[200:]])
        with self.assertRaisesRegex(ValueError, "ordered, unique, and contiguous"):
            estimator.measure([source[0], source[2], *source[3:]])
        non_utc = list(source)
        non_utc[5] = Candle(non_utc[5].timestamp.astimezone(dt.timezone(dt.timedelta(hours=1))),
                            non_utc[5].open, non_utc[5].high, non_utc[5].low, non_utc[5].close)
        with self.assertRaisesRegex(ValueError, "timezone-aware UTC"):
            estimator.measure(non_utc)

    def test_malformed_and_non_finite_ohlc_are_rejected(self):
        source = make_candles(exponential_prices(673, 0.0001))
        estimator = MomentumEstimator(MomentumConfig(windows_bars=(96, 288, 672),
                                                    agreement_windows_bars=(96, 288, 672)))
        malformed = list(source)
        invalid_ohlc = source[10]
        object.__setattr__(invalid_ohlc, "high", 99.0)
        malformed[10] = invalid_ohlc
        with self.assertRaisesRegex(ValueError, "invalid OHLC bounds"):
            estimator.measure(malformed)
        invalid = list(source)
        invalid_ohlc = source[10]
        object.__setattr__(invalid_ohlc, "open", float("nan"))
        invalid[10] = invalid_ohlc
        with self.assertRaisesRegex(ValueError, "OHLC values must be finite"):
            estimator.measure(invalid)


if __name__ == "__main__":
    unittest.main()
