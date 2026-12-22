from __future__ import annotations

import csv
import pathlib
import tempfile
import unittest
import zipfile

from tools.acquire_btc_market_data import archive_spec, validate_series, months


class AcquisitionPipelineTests(unittest.TestCase):
    def test_requested_month_range_is_inclusive_start_exclusive_end(self):
        import datetime as dt
        self.assertEqual([m.strftime("%Y-%m") for m in months(dt.date(2026, 9, 1), dt.date(2026, 12, 1))],
                         ["2026-09", "2026-10", "2026-11"])

    def test_official_archive_paths_keep_usdm_market_and_interval_explicit(self):
        url, name = archive_spec("klines", __import__("datetime").date(2020, 1, 1))
        self.assertIn("/futures/um/monthly/klines/BTCUSDT/15m/", url)
        self.assertEqual(name, "BTCUSDT-15m-2020-01.zip")
        funding_url, funding_name = archive_spec("fundingRate", __import__("datetime").date(2020, 1, 1))
        self.assertIn("/futures/um/monthly/fundingRate/BTCUSDT/", funding_url)
        self.assertEqual(funding_name, "BTCUSDT-fundingRate-2020-01.zip")

    def test_candle_validation_records_gap_without_inserting_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            rel = pathlib.Path("raw/kline.zip")
            (root / rel).parent.mkdir(parents=True)
            rows = [
                ["0", "100", "102", "99", "101", "10", "899999", "1000", "4", "5", "500"],
                ["1800000", "101", "103", "100", "102", "11", "2699999", "1100", "5", "6", "600"],
            ]
            with zipfile.ZipFile(root / rel, "w") as zf:
                zf.writestr("part.csv", "".join(",".join(row) + "\n" for row in rows))
            results = [{"category":"klines","month":"2020-01","status":"downloaded","path":rel.as_posix()}]
            stamps, report = validate_series(root, results, "klines")
            self.assertEqual(list(stamps), [0, 1800000])
            self.assertEqual(report["missing_intervals"], 1)
            self.assertEqual(report["invalid_row_count"], 0)
            with (root / "normalized" / "candles_15m.csv").open(newline="") as f:
                self.assertEqual(len(list(csv.reader(f))), 3)

    def test_negative_premium_values_are_valid_series_values(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            rel = pathlib.Path("raw/premium.zip")
            (root / rel).parent.mkdir(parents=True)
            row = ["0", "-0.001", "0.002", "-0.003", "0.001", "0", "59999", "0", "0", "0", "0"]
            with zipfile.ZipFile(root / rel, "w") as zf:
                zf.writestr("part.csv", ",".join(row) + "\n")
            results = [{"category":"premiumIndexKlines","month":"2020-01","status":"downloaded","path":rel.as_posix()}]
            _, report = validate_series(root, results, "premiumIndexKlines")
            self.assertEqual(report["invalid_row_count"], 0)


if __name__ == "__main__":
    unittest.main()
