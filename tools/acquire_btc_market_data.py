"""Acquire and validate immutable Binance USD-M BTCUSDT public archives.

Usage: python tools/acquire_btc_market_data.py --output "G:\\Athena's Datasets\\binance_usdm_btcusdt_2026-12-13"
The output directory is dataset-only; this script remains in the repository.
"""
from __future__ import annotations

import argparse
from array import array
import concurrent.futures
import csv
import datetime as dt
import hashlib
import io
import zipfile
import json
import pathlib
import urllib.error
import urllib.request
import zipfile

BASE = "https://data.binance.vision/data/futures/um/monthly"
START = dt.date(2019, 12, 1)
END = dt.date(2026, 9, 1)  # exclusive; last acquired source month is Aug 2026
INTERVALS = {"klines": "15m", "markPriceKlines": "1m", "indexPriceKlines": "1m", "premiumIndexKlines": "1m"}


def months(start=START, end=END):
    d = start
    while d < end:
        yield d
        d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str, timeout=60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Athena-market-data-handoff/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def archive_spec(category: str, month: dt.date):
    ym = month.strftime("%Y-%m")
    interval = INTERVALS.get(category)
    filename = f"BTCUSDT-{interval}-{ym}.zip" if interval else f"BTCUSDT-fundingRate-{ym}.zip"
    suffix = f"BTCUSDT/{interval}/" if interval else "BTCUSDT/"
    return f"{BASE}/{category}/{suffix}{filename}", filename


def load_zip(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"expected one CSV inside archive, got {names}")
        with zf.open(names[0]) as binary:
            import codecs
            reader = csv.reader(io.TextIOWrapper(binary, encoding="utf-8-sig", newline=""))
            yield from reader


def download_one(root: pathlib.Path, category: str, month: dt.date):
    url, filename = archive_spec(category, month)
    rel = pathlib.Path("raw/futures/um/monthly") / category / "BTCUSDT"
    if category in INTERVALS:
        rel /= INTERVALS[category]
    dest = root / rel / filename
    checksum_url = url + ".CHECKSUM"
    try:
        checksum_body = fetch(checksum_url)
        checksum = checksum_body.decode("utf-8").split()[0].lower()
        archive = dest.read_bytes() if dest.exists() else fetch(url)
        digest = sha(archive)
        if digest != checksum:
            raise ValueError(f"publisher checksum mismatch {digest} != {checksum}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(archive)
        (dest.parent / (filename + ".CHECKSUM")).write_bytes(checksum_body)
        row_count = sum(1 for _ in load_zip(archive))
        return {"category": category, "month": month.strftime("%Y-%m"), "url": url,
                "path": dest.relative_to(root).as_posix(), "sha256": digest,
                "publisher_checksum": checksum, "rows": row_count, "status": "downloaded"}
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError, zipfile.BadZipFile) as exc:
        return {"category": category, "month": month.strftime("%Y-%m"), "url": url,
                "status": "unavailable_or_rejected", "reason": str(exc)}


def validate_series(root, results, category):
    records = array("q")
    errors = []
    invalid_count = 0
    out = root / "normalized" / ("candles_15m.csv" if category == "klines" else f"{category}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as stream:
      writer = csv.writer(stream, lineterminator="\n")
      writer.writerow(["open_time_ms","open","high","low","close","volume","close_time_ms","quote_volume","trade_count","taker_buy_base_volume","taker_buy_quote_volume"] if category in INTERVALS else ["symbol","calc_time_ms","funding_interval_hours","last_funding_rate","timestamp_semantics","source_fields"])
      for item in sorted(results, key=lambda i:i["month"]):
        if item["category"] != category or item["status"] != "downloaded":
            continue
        data = (root / item["path"]).read_bytes()
        for n, row in enumerate(load_zip(data), 1):
            try:
                if category == "fundingRate":
                    if row and row[0].lower() in {"symbol", "calc_time"}:
                        continue
                    if len(row) in {2,3} and row[0].isdigit():
                        stamp, *vals = row
                        symbol = "BTCUSDT"
                        interval = vals[0] if len(vals) == 2 else ""
                        rate = vals[-1]
                        tail = ["source_calc_time_unverified_vs_actual_fundingTime"]
                    else:
                        symbol, stamp, rate, *tail = row
                    t = int(stamp); float(rate)
                    writer.writerow([symbol,t,interval,rate,"calc_time_not_yet_verified_as_fundingTime",json.dumps(tail,separators=(",",":"))])
                    records.append(t)
                else:
                    if row and row[0].lower() in {"open_time", "open time"}:
                        continue
                    t = int(row[0]); o, h, l, c, v = map(float, row[1:6]); close_t = int(row[6])
                    if not all(map(lambda x: __import__("math").isfinite(x), (o,h,l,c,v))): raise ValueError("nonfinite OHLCV")
                    if (category != "premiumIndexKlines" and min(o,h,l,c) <= 0) or v < 0 or h < max(o,l,c) or l > min(o,h,c): raise ValueError("invalid OHLCV bounds")
                    interval_ms = 900_000 if category == "klines" else 60_000
                    if t % interval_ms: raise ValueError("misaligned open time")
                    writer.writerow(row[:11])
                    records.append(t)
            except Exception as exc:
                invalid_count += 1
                if len(errors) < 100:
                    errors.append({"file": item["path"], "row": n, "reason": str(exc)})
    stamps = records
    duplicates = sum(1 for a, b in zip(stamps, stamps[1:]) if a == b)
    out_of_order = sum(1 for a, b in zip(stamps, stamps[1:]) if b < a)
    gaps = []
    if category in INTERVALS:
        step = 900_000 if category == "klines" else 60_000
        for a, b in zip(stamps, stamps[1:]):
            if b - a > step:
                missing=(b-a)//step-1
                if gaps and gaps[-1]["next_ms"] == a and gaps[-1]["missing_intervals"] == 0:
                    gaps[-1]["next_ms"]=b; gaps[-1]["missing_intervals"]=missing
                else:
                    gaps.append({"previous_ms": a, "next_ms": b, "missing_intervals": missing})
    return records, {"category": category, "rows": len(records), "first_time_ms": stamps[0] if stamps else None,
                     "last_time_ms": stamps[-1] if stamps else None, "duplicates": duplicates, "out_of_order":out_of_order,
                     "missing_intervals": sum(x["missing_intervals"] for x in gaps), "gaps": gaps,
                     "invalid_row_count":invalid_count, "invalid_rows_first_100": errors}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True, type=pathlib.Path)
    p.add_argument("--start-month", default=START.strftime("%Y-%m"), help="inclusive UTC month YYYY-MM")
    p.add_argument("--end-month-exclusive", default=END.strftime("%Y-%m"), help="exclusive UTC month YYYY-MM")
    p.add_argument("--series", nargs="+", choices=(*INTERVALS.keys(), "fundingRate"), default=[*INTERVALS.keys(), "fundingRate"])
    args = p.parse_args()
    try:
        start = dt.datetime.strptime(args.start_month, "%Y-%m").date().replace(day=1)
        end = dt.datetime.strptime(args.end_month_exclusive, "%Y-%m").date().replace(day=1)
    except ValueError as exc:
        p.error(f"invalid month bound: {exc}")
    if end <= start:
        p.error("end-month-exclusive must be after start-month")
    root = args.output.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    categories = tuple(dict.fromkeys(args.series))
    requested_months = tuple(months(start, end))
    specs = [(category, month) for category in categories for month in requested_months]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(download_one, root, cat, mon) for cat, mon in specs]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            if len(results) % 20 == 0:
                print(f"checked {len(results)}/{len(specs)} archive objects", flush=True)
    reports = {}
    all_records = {}
    for category in categories:
        records, report = validate_series(root, results, category)
        all_records[category] = records
        reports[category] = report
    aligned = {}
    if "klines" in all_records:
        trade = all_records["klines"]
        for k in categories:
            if k == "klines": continue
            stamps = all_records[k]
            i=j=shared=0
            while i<len(trade) and j<len(stamps):
                if trade[i]==stamps[j]: shared+=1; i+=1; j+=1
                elif trade[i]<stamps[j]: i+=1
                else: j+=1
            aligned[k] = {"shared_15m_open_timestamps": shared,
                           "missing_15m_open_timestamps": len(trade)-shared,
                           "15m_open_match_fraction": shared/len(trade) if trade else None}
    reference_categories=("markPriceKlines","indexPriceKlines","premiumIndexKlines")
    if all(k in all_records for k in reference_categories):
        refs=[all_records[k] for k in reference_categories]
        i=j=k=common=0
        while i<len(refs[0]) and j<len(refs[1]) and k<len(refs[2]):
            x,y,z=refs[0][i],refs[1][j],refs[2][k]
            if x==y==z: common+=1; i+=1; j+=1; k+=1
            else:
                m=max(x,y,z)
                if x<m: i+=1
                if y<m: j+=1
                if z<m: k+=1
        aligned["reference_series_common_timestamps"]={"mark_index_premium_common_1m_rows":common}
    inventory=[]
    for item in sorted(results,key=lambda r:(r["category"],r["month"])):
        if item["status"]!="downloaded": continue
        month=dt.datetime.strptime(item["month"],"%Y-%m").replace(tzinfo=dt.timezone.utc)
        month_end=(month.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
        inventory.append({"path":item["path"],"data_type":item["category"],"sha256":item["sha256"],
                          "row_count":item["rows"],"source_sha256":item["sha256"],"source_archive":pathlib.Path(item["path"]).name,
                          "publisher_checksum_verified":True,"schema_version":"binance.um.archive.v1",
                          "coverage_start_utc":month.isoformat(),"coverage_end_utc":month_end.isoformat()})
    (root / "reports").mkdir(exist_ok=True)
    failures=[{k:v for k,v in item.items() if k!="_rows"} for item in results if item["status"]!="downloaded"]
    coverage_report={"range_utc":{"requested_start":start.isoformat()+"T00:00:00Z","requested_end_exclusive":end.isoformat()+"T00:00:00Z"},
                     "series":reports,"alignment":aligned,"archive_objects":{"requested":len(results),"downloaded":len(results)-len(failures),"unavailable_or_rejected":failures}}
    (root / "reports" / "coverage_validation.json").write_text(json.dumps(coverage_report, indent=2)+"\n", encoding="utf-8")
    narrative=["# BTCUSDT USD-M data quality report", "", "Raw archive SHA-256 matched each publisher CHECKSUM before parsing. No rows were repaired or synthesized.", "", "Only requested series are included. Funding timestamps, if present, are `calc_time` and are not assumed to be settlement times.", "", "Missing/unavailable archive objects are enumerated in coverage_validation.json. `invalid_row_count`, duplicate, and ordering results are per-series. No forward fill was applied.", ""]
    (root / "reports" / "data_quality_report.md").write_text("\n".join(narrative),encoding="utf-8")
    (root / "manifests").mkdir(exist_ok=True)
    candle=reports["klines"]
    first=dt.datetime.fromtimestamp(candle["first_time_ms"]/1000,dt.timezone.utc)
    last=dt.datetime.fromtimestamp(candle["last_time_ms"]/1000,dt.timezone.utc)
    gaps=[{"previous_observation_utc":dt.datetime.fromtimestamp(g["previous_ms"]/1000,dt.timezone.utc).isoformat(),
           "next_observation_utc":dt.datetime.fromtimestamp(g["next_ms"]/1000,dt.timezone.utc).isoformat(),
           "missing_intervals":g["missing_intervals"],"interval":r["category"],"disposition":"documented source gap; no synthetic fill"}
          for r in reports.values() for g in r.get("gaps",[])]
    manifest = {"schema_version":"athena.market_data_manifest.v1", "dataset_id":root.name,
                "venue":"binance", "market_type":"usdm_perpetual", "symbol":"BTCUSDT",
                "contract_type":"perpetual", "margin_asset":"USDT", "quantity_unit":"BTC",
                "interval":"; ".join(("15m trade candles" if x=="klines" else f"1m {x}" if x in INTERVALS else "irregular funding events") for x in categories),
                "timestamp_unit_raw":"unix_ms", "timestamp_semantics":"kline open time UTC; funding archive calc_time UTC (not independently verified as fundingTime)",
                "coverage_utc":{"start_inclusive":first.isoformat(),"end_exclusive":(last+dt.timedelta(minutes=15)).isoformat(),"first_observed":first.isoformat(),"last_observed":last.isoformat()},
                "retrieved_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(), "source":{"publisher":"Binance","product":"USD-M Futures public archive","endpoint_or_archive_category":"futures/um/monthly","source_urls":["https://data.binance.vision/data/futures/um/monthly/"]},
                "files":inventory, "known_gaps":gaps, "validation_status":"passed_with_documented_gaps" if any(r.get("gaps") for r in reports.values()) else "passed", "notes":["Raw ZIPs and publisher checksum sidecars are preserved byte-for-byte.","Exact per-object source URLs and availability are in reports/source_inventory.json.",f"Requested months: {start:%Y-%m} through {(end-dt.timedelta(days=1)):%Y-%m} inclusive."]}
    (root / "manifests" / "manifest.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
    source_inventory={"retrieved_at_utc":manifest["retrieved_at_utc"],"objects":[{"category":r["category"],"month":r["month"],"url":r["url"],"checksum_url":r["url"]+".CHECKSUM","status":r["status"],"sha256":r.get("sha256"),"publisher_checksum":r.get("publisher_checksum"),"row_count":r.get("rows"),"reason":r.get("reason")} for r in sorted(results,key=lambda r:(r["category"],r["month"]))]}
    (root / "reports" / "source_inventory.json").write_text(json.dumps(source_inventory,indent=2)+"\n",encoding="utf-8")
    (root / "README.md").write_text(f"# Binance USD-M BTCUSDT perpetual data package\n\nRaw monthly archives and publisher checksum-verified files are under raw/. Normalized CSVs are under normalized/. See manifests/manifest.json and reports/coverage_validation.json. Requested months: {start:%Y-%m} through {(end-dt.timedelta(days=1)):%Y-%m} inclusive. No observations are synthesized.\n", encoding="utf-8")
    with (root / "checksums.sha256").open("w",encoding="utf-8",newline="\n") as cf:
        for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name!="checksums.sha256"):
            cf.write(f"{sha(path.read_bytes())}  {path.relative_to(root).as_posix()}\n")
    print(root)
    print(json.dumps({k:{x:v for x,v in report.items() if x not in {"gaps","invalid_rows_first_100"}} for k,report in reports.items()}, indent=2))


if __name__ == "__main__":
    main()
