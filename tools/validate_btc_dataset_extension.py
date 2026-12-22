"""Validate complete monthly BTC candle handoff continuity without merging files."""
from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path

STEP_MS = 900_000


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def records(path: Path) -> list[tuple[int, tuple[float, ...]]]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            stamp = int(row["open_time_ms"])
            values = tuple(float(row[key]) for key in (
                "open", "high", "low", "close", "volume", "quote_volume",
                "taker_buy_base_volume", "taker_buy_quote_volume",
            ))
            if stamp % STEP_MS:
                raise ValueError(f"unaligned timestamp {stamp}")
            open_price, high, low, close, volume, quote, taker_base, taker_quote = values
            if min(open_price, high, low, close) <= 0 or low > min(open_price, close) or high < max(open_price, close):
                raise ValueError(f"invalid OHLC at {stamp}")
            if min(volume, quote, taker_base, taker_quote) < 0 or taker_base > volume + 1e-8 or taker_quote > quote + 1e-6:
                raise ValueError(f"invalid volume at {stamp}")
            rows.append((stamp, values))
    if any(right[0] <= left[0] for left, right in zip(rows, rows[1:])):
        raise ValueError(f"duplicate/unordered rows in {path}")
    return rows


def complete_months(rows: list[tuple[int, tuple[float, ...]]], label: str) -> list[str]:
    if not rows:
        raise ValueError(f"{label} has no candle rows")
    first = dt.datetime.fromtimestamp(rows[0][0] / 1000, dt.timezone.utc)
    last = dt.datetime.fromtimestamp(rows[-1][0] / 1000, dt.timezone.utc)
    month = first.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if first != month:
        raise ValueError(f"{label} starts inside a calendar month: {first.isoformat()}")
    result = []
    expected_rows = 0
    while month <= last:
        result.append(month.strftime("%Y-%m"))
        expected_rows += calendar.monthrange(month.year, month.month)[1] * 96
        month = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    expected_last = int((month - dt.timedelta(minutes=15)).timestamp() * 1000)
    if last.timestamp() * 1000 != expected_last or len(rows) != expected_rows:
        raise ValueError(
            f"{label} contains an incomplete month: rows={len(rows)} expected={expected_rows}, "
            f"last_open_ms={rows[-1][0]} expected_last_open_ms={expected_last}"
        )
    return result


def validate(existing: Path, extension: Path) -> dict[str, object]:
    old_path = existing / "normalized" / "candles_15m.csv"
    new_path = extension / "normalized" / "candles_15m.csv"
    old, new = records(old_path), records(new_path)
    old_months = complete_months(old, "existing package")
    new_months = complete_months(new, "extension package")
    old_gaps = sum(max(0, (right[0] - left[0]) // STEP_MS - 1) for left, right in zip(old, old[1:]))
    new_gaps = sum(max(0, (right[0] - left[0]) // STEP_MS - 1) for left, right in zip(new, new[1:]))
    boundary = new[0][0] - old[-1][0]
    if boundary != STEP_MS:
        raise ValueError(f"extension boundary is {boundary}ms, expected {STEP_MS}ms")
    if old_gaps or new_gaps:
        raise ValueError(f"gaps found old={old_gaps} extension={new_gaps}")
    failures = []
    for line in (extension / "checksums.sha256").read_text(encoding="utf-8").splitlines():
        digest, relative = line.split("  ", 1)
        path = extension / relative
        if not path.is_file() or sha(path) != digest:
            failures.append(relative)
    if failures:
        raise ValueError(f"package checksum failures: {failures}")
    return {
        "existing": {"path": str(existing.resolve()), "rows": len(old), "complete_months": old_months,
                     "first_open_ms": old[0][0], "last_open_ms": old[-1][0],
                     "csv_sha256": sha(old_path), "gaps": old_gaps},
        "extension": {"path": str(extension.resolve()), "rows": len(new), "complete_months": new_months,
                      "first_open_ms": new[0][0], "last_open_ms": new[-1][0],
                      "csv_sha256": sha(new_path), "gaps": new_gaps},
        "boundary_delta_ms": boundary, "overlap_rows": 0, "package_checksum_failures": 0,
        "compatibility": "continuous exact 15-minute boundary; kept as separate datasets",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--existing", type=Path, required=True)
    parser.add_argument("--extension", type=Path, required=True)
    parser.add_argument("--required-start-month", default="2026-09")
    parser.add_argument("--minimum-months", type=int, default=12)
    args = parser.parse_args()
    if args.minimum_months <= 0:
        parser.error("--minimum-months must be positive")
    result = validate(args.existing, args.extension)
    months = result["extension"]["complete_months"]
    start = dt.datetime.strptime(args.required_start_month, "%Y-%m").replace(tzinfo=dt.timezone.utc)
    expected = [((start + dt.timedelta(days=32 * offset)).replace(day=1)).strftime("%Y-%m")
                for offset in range(len(months))]
    if not months or months[0] != args.required_start_month or months != expected:
        raise ValueError(f"extension months must be continuous from {args.required_start_month}; observed={months}")
    remaining = max(0, args.minimum_months - len(months))
    status = "does_not_meet_independent_validation_minimum" if remaining else "coverage_minimum_met_pending_frozen_statistical_gate"
    gate = {
        "status": status, "verified_extension_months": len(months), "verified_months": months,
        "minimum_required_months": args.minimum_months, "remaining_months": remaining,
        "independent_forecasts_run": False, "high_volatility_minimum_assessed": False,
        "compatibility": result,
    }
    (args.extension / "reports" / "compatibility_validation.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (args.extension / "reports" / "independent_validation_gate.json").write_text(
        json.dumps(gate, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (args.extension / "checksums.sha256").open("w", encoding="utf-8", newline="\n") as stream:
        for item in sorted(path for path in args.extension.rglob("*") if path.is_file() and path.name != "checksums.sha256"):
            stream.write(f"{sha(item)}  {item.relative_to(args.extension).as_posix()}\n")
    print(json.dumps(gate, indent=2))


if __name__ == "__main__":
    main()
