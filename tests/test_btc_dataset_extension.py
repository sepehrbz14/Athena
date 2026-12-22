import csv
import datetime as dt
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
from validate_btc_dataset_extension import validate  # noqa: E402

FIELDS = [
    "open_time_ms", "open", "high", "low", "close", "volume", "close_time_ms",
    "quote_volume", "trade_count", "taker_buy_base_volume", "taker_buy_quote_volume",
]


def month_stamps(year: int, month: int) -> list[int]:
    start = dt.datetime(year, month, 1, tzinfo=dt.timezone.utc)
    end = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    count = int((end - start).total_seconds() // 900)
    return [int((start + dt.timedelta(minutes=15 * index)).timestamp() * 1000) for index in range(count)]


def package(root: Path, stamps: list[int]) -> None:
    normalized = root / "normalized"
    normalized.mkdir(parents=True)
    path = normalized / "candles_15m.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for stamp in stamps:
            writer.writerow(dict(zip(FIELDS, [
                stamp, "100", "101", "99", "100", "1", stamp + 899999,
                "100", "2", "0.5", "50",
            ])))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "checksums.sha256").write_text(
        f"{digest}  normalized/candles_15m.csv\n", encoding="utf-8"
    )


class BTCDataExtensionTests(unittest.TestCase):
    def test_complete_month_boundary_and_checksum_are_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing, extension = root / "existing", root / "extension"
            package(existing, month_stamps(2020, 1))
            package(extension, month_stamps(2020, 2))
            result = validate(existing, extension)
            self.assertEqual(result["boundary_delta_ms"], 900000)
            self.assertEqual(result["overlap_rows"], 0)
            self.assertEqual(result["extension"]["complete_months"], ["2020-02"])

    def test_boundary_gap_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing, extension = root / "existing", root / "extension"
            package(existing, month_stamps(2020, 1))
            package(extension, month_stamps(2020, 3))
            with self.assertRaisesRegex(ValueError, "boundary"):
                validate(existing, extension)

    def test_incomplete_calendar_month_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing, extension = root / "existing", root / "extension"
            package(existing, month_stamps(2020, 1))
            package(extension, month_stamps(2020, 2)[:10])
            with self.assertRaisesRegex(ValueError, "incomplete month"):
                validate(existing, extension)

    def test_corrupted_package_checksum_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing, extension = root / "existing", root / "extension"
            package(existing, month_stamps(2020, 1))
            package(extension, month_stamps(2020, 2))
            (extension / "checksums.sha256").write_text(
                "0" * 64 + "  normalized/candles_15m.csv\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "checksum"):
                validate(existing, extension)


if __name__ == "__main__":
    unittest.main()
