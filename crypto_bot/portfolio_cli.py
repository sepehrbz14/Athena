"""Reproducible, fail-closed portfolio run and report command line interface.

The command consumes one explicit declarative JSON input, runs the shared
portfolio simulator, and publishes a new immutable report directory. It does
not discover datasets, access research artifacts, or overwrite prior outputs.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, fields
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from .models import Candle, Side
from .portfolio_simulator import (
    ConcurrentPortfolioSimulator,
    DecisionProvenance,
    MarketBar,
    PortfolioDecision,
    PortfolioRiskConfig,
)
from .reporting import assert_trade_reconciliation, normalize_trade, trade_metrics


INPUT_SCHEMA = "athena.portfolio_run_input.v1"
REPORT_SCHEMA = "athena.portfolio_run_report.v1"


class PortfolioCliError(ValueError):
    """Malformed inputs, unsafe output paths, or unverifiable report contents."""


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PortfolioCliError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise PortfolioCliError(f"non-finite JSON number is forbidden: {value}")


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _read_input(path: Path) -> tuple[dict[str, Any], str]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise PortfolioCliError(f"cannot read explicit input file: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PortfolioCliError(f"input must be valid UTF-8 JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise PortfolioCliError("input root must be a JSON object")
    allowed = {"schema_version", "configuration", "bars", "decisions"}
    unknown = set(value) - allowed
    missing = {"schema_version", "bars", "decisions"} - set(value)
    if unknown or missing:
        raise PortfolioCliError(
            f"input keys invalid; unknown={sorted(unknown)} missing={sorted(missing)}"
        )
    if value["schema_version"] != INPUT_SCHEMA:
        raise PortfolioCliError(f"schema_version must be {INPUT_SCHEMA}")
    return value, digest


def _timestamp(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise PortfolioCliError(f"{label} must be an ISO-8601 string")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PortfolioCliError(f"{label} is malformed: {value}") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise PortfolioCliError(f"{label} must include a timezone")
    return result


def _strict_object(value, allowed, required, label):
    if not isinstance(value, dict):
        raise PortfolioCliError(f"{label} must be an object")
    unknown = set(value) - set(allowed)
    missing = set(required) - set(value)
    if unknown or missing:
        raise PortfolioCliError(
            f"{label} keys invalid; unknown={sorted(unknown)} missing={sorted(missing)}"
        )
    return value


def _finite_number(value, label, *, positive=False, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PortfolioCliError(f"{label} must be numeric")
    value = float(value)
    if not math.isfinite(value):
        raise PortfolioCliError(f"{label} must be finite")
    if positive and value <= 0:
        raise PortfolioCliError(f"{label} must be positive")
    if nonnegative and value < 0:
        raise PortfolioCliError(f"{label} must be nonnegative")
    return value


def _load_configuration(value) -> PortfolioRiskConfig:
    if value is None:
        return PortfolioRiskConfig()
    names = {field.name for field in fields(PortfolioRiskConfig)}
    config = _strict_object(value, names, set(), "configuration")
    parsed = dict(config)
    if "instrument_maintenance_margin_rates" in parsed:
        rates = parsed["instrument_maintenance_margin_rates"]
        if not isinstance(rates, list):
            raise PortfolioCliError("instrument_maintenance_margin_rates must be an array")
        parsed["instrument_maintenance_margin_rates"] = tuple(
            tuple(item) if isinstance(item, list) else item for item in rates
        )
    try:
        return PortfolioRiskConfig(**parsed)
    except (TypeError, ValueError) as exc:
        raise PortfolioCliError(f"invalid portfolio configuration: {exc}") from exc


def _load_bars(value) -> list[MarketBar]:
    if not isinstance(value, list) or not value:
        raise PortfolioCliError("bars must be a nonempty array")
    result = []
    required = {"instrument_id", "timestamp", "open", "high", "low", "close", "volume"}
    for index, row in enumerate(value):
        _strict_object(row, required, required, f"bars[{index}]")
        try:
            candle = Candle(
                _timestamp(row["timestamp"], f"bars[{index}].timestamp"),
                _finite_number(row["open"], f"bars[{index}].open", positive=True),
                _finite_number(row["high"], f"bars[{index}].high", positive=True),
                _finite_number(row["low"], f"bars[{index}].low", positive=True),
                _finite_number(row["close"], f"bars[{index}].close", positive=True),
                _finite_number(row["volume"], f"bars[{index}].volume", nonnegative=True),
            )
        except ValueError as exc:
            raise PortfolioCliError(f"bars[{index}] is invalid: {exc}") from exc
        result.append(MarketBar(row["instrument_id"], candle))
    return result


def _load_decisions(value) -> list[PortfolioDecision]:
    if not isinstance(value, list):
        raise PortfolioCliError("decisions must be an array")
    required = {
        "strategy_id", "instrument_id", "direction", "confidence",
        "risk_budget_usdt", "signal_id", "available_at", "reference_price",
        "stop_price", "take_profit", "provenance",
    }
    result = []
    for index, row in enumerate(value):
        label = f"decisions[{index}]"
        _strict_object(row, required, required, label)
        provenance_value = _strict_object(
            row["provenance"], {"origin", "artifact_sha256", "schema_version"},
            {"origin", "artifact_sha256", "schema_version"}, f"{label}.provenance",
        )
        if (isinstance(row["signal_id"], bool)
                or not isinstance(row["signal_id"], (int, str))
                or (isinstance(row["signal_id"], str)
                    and (not row["signal_id"] or row["signal_id"].strip() != row["signal_id"]))):
            raise PortfolioCliError(f"{label}.signal_id must be a nonempty string or integer")
        if row["direction"] not in (Side.LONG.value, Side.SHORT.value):
            raise PortfolioCliError(f"{label}.direction must be long or short")
        try:
            provenance = DecisionProvenance(
                provenance_value["origin"], provenance_value["artifact_sha256"],
                provenance_value["schema_version"],
            )
            result.append(PortfolioDecision(
                strategy_id=row["strategy_id"], instrument_id=row["instrument_id"],
                direction=row["direction"],
                confidence=_finite_number(row["confidence"], f"{label}.confidence"),
                risk_budget_usdt=_finite_number(
                    row["risk_budget_usdt"], f"{label}.risk_budget_usdt",
                ),
                signal_id=row["signal_id"],
                available_at=_timestamp(row["available_at"], f"{label}.available_at"),
                reference_price=_finite_number(
                    row["reference_price"], f"{label}.reference_price", positive=True,
                ),
                stop_price=_finite_number(
                    row["stop_price"], f"{label}.stop_price", positive=True,
                ),
                take_profit=(None if row["take_profit"] is None else _finite_number(
                    row["take_profit"], f"{label}.take_profit", positive=True,
                )),
                provenance=provenance,
            ))
        except (TypeError, ValueError) as exc:
            raise PortfolioCliError(f"{label} is invalid: {exc}") from exc
    return result


def _source_revision(root: Path) -> tuple[str, bool, dict[str, str]]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"], cwd=root,
            check=True, capture_output=True, text=True,
        ).stdout.splitlines()
        source_paths = (
            "crypto_bot/portfolio_cli.py", "crypto_bot/portfolio_simulator.py",
            "crypto_bot/portfolio_ledger.py", "crypto_bot/execution.py",
            "crypto_bot/models.py", "crypto_bot/reporting.py",
            "crypto_bot/portfolio_paper_replay.py",
            "crypto_bot/frozen_signal_ingestion.py", "pyproject.toml",
            "schemas/athena2_frozen_signal_v1.schema.json",
            "schemas/athena_frozen_signal_input_manifest_v1.schema.json",
            "schemas/athena_frozen_signal_capture_metadata_v1.schema.json",
            "schemas/athena_frozen_signal_ingestion_manifest_v1.schema.json",
        )
        dirty = any(any(path in line[3:] for path in source_paths) for line in status)
        hashes = {
            name: hashlib.sha256(
                (root / name).read_bytes().replace(b"\r\n", b"\n"),
            ).hexdigest()
            for name in source_paths
        }
        if not commit:
            raise PortfolioCliError("cannot determine source commit")
        return commit, dirty, hashes
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PortfolioCliError(f"cannot verify source revision: {exc}") from exc


def _csv_bytes(rows: list[dict[str, Any]], columns: list[str]) -> bytes:
    from io import StringIO
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="raise",
                            lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def _json_bytes(value) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def _finite_metrics(rows):
    # Infinity denotes an undefined finite ratio (wins with no losses); JSON
    # has no portable Infinity value, so the report records null.
    return {key: (None if isinstance(value, float) and not math.isfinite(value) else value)
            for key, value in trade_metrics(rows).items()}


def _typed_signal_id(value: int | str) -> tuple[str, int | str]:
    return ("int" if isinstance(value, int) and not isinstance(value, bool) else "str", value)


def _trade_rows(result, slippage_bps: float) -> list[dict[str, Any]]:
    exits = [event for event in result.events
             if event.event_type in {"POSITION_CLOSED", "LIQUIDATION_FILL"}]
    consumed: set[int] = set()
    rows = []
    for trade in result.trades:
        event_index = next((
            index for index, event in enumerate(exits)
            if index not in consumed and event.signal_id == trade.signal_id
            and event.timestamp == trade.exit_time
            and _exit_event_matches_trade(event, trade)
        ), None)
        if event_index is None:
            raise PortfolioCliError(
                f"trade {trade.trade_id} has no matching instrument exit event"
            )
        consumed.add(event_index)
        event = exits[event_index]
        normalized = normalize_trade(trade, slippage_bps / 10_000)
        normalized["instrument_id"] = event.instrument_id
        normalized["event_type"] = event.event_type
        rows.append(normalized)
    return rows


def _exit_event_matches_trade(event, trade) -> bool:
    if event.event_type == "POSITION_CLOSED":
        return (trade.order_id is not None
                and event.order_id == f"order-{trade.order_id:08d}")
    if event.event_type == "LIQUIDATION_FILL":
        return (trade.trade_id is not None
                and event.order_id == f"liquidation-order-{trade.trade_id:08d}")
    return False


def _build_artifacts(result, config, input_sha, configuration_sha,
                     source_commit, source_dirty, source_hashes,
                     input_name, bars, decisions, *, extra_files=None,
                     manifest_extra=None) -> dict[str, bytes]:
    trade_rows = _trade_rows(result, config.slippage_bps)
    journal_rows = [entry.as_schema_record() for entry in result.ledger.journal]
    fee_debits = sum(
        -float(row["amount_usdt"]) for row in journal_rows
        if row["entry_type"] in {"ENTRY_FEE", "EXIT_FEE"} and float(row["amount_usdt"]) < 0
    )
    funding_cash_flow = sum(
        float(row["amount_usdt"]) for row in journal_rows
        if row["entry_type"] == "FUNDING"
    )
    total_slippage = sum(float(row["slippage_cost"]) for row in trade_rows)
    max_drawdown = max(
        (snapshot.drawdown_fraction for snapshot in result.snapshots), default=0.0,
    )
    rejection_counts: dict[str, int] = {}
    for rejection in result.rejections:
        rejection_counts[rejection.reason] = rejection_counts.get(rejection.reason, 0) + 1
    exit_reasons: dict[str, int] = {}
    for trade in result.trades:
        exit_reasons[trade.exit_reason] = exit_reasons.get(trade.exit_reason, 0) + 1
    final = result.final_snapshot
    assert_trade_reconciliation(trade_rows)
    all_metrics = _finite_metrics(trade_rows)
    per_instrument: dict[str, list[dict[str, Any]]] = {}
    for row in trade_rows:
        per_instrument.setdefault(row["instrument_id"], []).append(row)
    summary = {
        "schema_version": REPORT_SCHEMA,
        "run_sha256": result.deterministic_sha256,
        "account_id": result.ledger.account_id,
        "initial_equity_usdt": float(result.ledger.initial_cash),
        "final_cash_usdt": final.cash_usdt,
        "final_equity_usdt": final.equity_usdt,
        "net_pnl_usdt": final.equity_usdt - float(result.ledger.initial_cash),
        "max_drawdown_fraction": max_drawdown,
        "safety_state": final.safety_state.value,
        "liquidation_required": final.liquidation_required,
        "used_margin_usdt": final.used_margin_usdt,
        "reserved_margin_usdt": final.reserved_margin_usdt,
        "reserved_collateral_usdt": final.reserved_collateral_usdt,
        "free_collateral_usdt": final.available_collateral_usdt,
        "maintenance_margin_usdt": final.maintenance_margin_usdt,
        "maintenance_margin_utilization": final.margin_utilization,
        "initial_margin_utilization": final.initial_margin_utilization,
        "gross_exposure_usdt": final.gross_exposure_usdt,
        "aggregate_stop_risk_usdt": final.aggregate_stop_risk_usdt,
        "position_count": len(final.positions),
        "pending_order_count": len(final.pending_orders),
        "trade_count": len(trade_rows),
        "trade_metrics": all_metrics,
        "rejection_count": len(result.rejections),
        "rejection_counts": dict(sorted(rejection_counts.items())),
        "exit_reason_counts": dict(sorted(exit_reasons.items())),
        "fee_debits_usdt": fee_debits,
        "funding_cash_flow_usdt": funding_cash_flow,
        "trade_slippage_cost_usdt": total_slippage,
        "ledger_reconciliation": {
            key: float(value) for key, value in result.ledger.reconcile({
                row.position_id: row.mark_price for row in final.positions
            }).items()
        },
    }
    account_rows = [{
        "timestamp": row.timestamp.isoformat(),
        "cash_usdt": row.cash_usdt, "equity_usdt": row.equity_usdt,
        "available_collateral_usdt": row.available_collateral_usdt,
        "used_margin_usdt": row.used_margin_usdt,
        "reserved_margin_usdt": row.reserved_margin_usdt,
        "reserved_collateral_usdt": row.reserved_collateral_usdt,
        "gross_exposure_usdt": row.gross_exposure_usdt,
        "aggregate_stop_risk_usdt": row.aggregate_stop_risk_usdt,
        "maintenance_margin_usdt": row.maintenance_margin_usdt,
        "margin_utilization": row.margin_utilization,
        "initial_margin_utilization": row.initial_margin_utilization,
        "safety_state": row.safety_state.value,
        "liquidation_required": row.liquidation_required,
        "position_count": len(row.positions),
        "pending_order_count": len(row.pending_orders),
        "drawdown_fraction": row.drawdown_fraction,
    } for row in result.snapshots]
    position_rows = [{
        "timestamp": snapshot.timestamp.isoformat(),
        "position_id": position.position_id,
        "instrument_id": position.instrument_id,
        "strategy_id": position.strategy_id,
        "signal_id": position.signal_id,
        "direction": position.direction,
        "quantity": position.quantity,
        "average_entry_price": position.average_entry_price,
        "mark_price": position.mark_price,
        "stop_price": position.stop_price,
        "notional_usdt": position.notional_usdt,
        "stop_risk_usdt": position.stop_risk_usdt,
        "maintenance_margin_usdt": position.maintenance_margin_usdt,
        "risk_contribution_fraction": position.risk_contribution_fraction,
    } for snapshot in result.snapshots for position in snapshot.positions]
    event_jsonl = b"".join(
        _canonical_json({
            "timestamp": event.timestamp.isoformat(),
            "event_type": event.event_type, "instrument_id": event.instrument_id,
            "signal_id": event.signal_id, "order_id": event.order_id,
            "detail": event.detail,
        }) + b"\n" for event in result.events
    )
    rejection_rows = [{
        "timestamp": row.timestamp.isoformat(), "decision_id": row.decision_id,
        "instrument_id": row.instrument_id, "strategy_id": row.strategy_id,
        "signal_id": row.signal_id, "reason": row.reason, "detail": row.detail,
    } for row in result.rejections]
    order_rows = [{
        "timestamp": event.timestamp.isoformat(), "event_type": event.event_type,
        "instrument_id": event.instrument_id, "signal_id": event.signal_id,
        "order_id": event.order_id, "detail": event.detail,
    } for event in result.events if event.order_id is not None and event.event_type.startswith((
        "ENTRY_", "ORDER_", "LIQUIDATION_",
    ))]
    bars_by_time = {(bar.instrument_id, bar.candle.timestamp): bar.candle for bar in bars}
    decisions_by_identity = {
        (decision.instrument_id, _typed_signal_id(decision.signal_id)): decision
        for decision in decisions
    }
    fill_rows = []
    for event in result.events:
        if event.event_type not in {"ENTRY_FILL", "POSITION_CLOSED", "LIQUIDATION_FILL"}:
            continue
        detail = {}
        for component in event.detail.split(";"):
            if "=" in component:
                key, value = component.split("=", 1)
                detail[key] = value
        fill_price = detail.get("fill_price", detail.get("price"))
        quantity = detail.get("quantity")
        fee = detail.get("fee")
        slippage = detail.get("slippage")
        if event.event_type == "POSITION_CLOSED":
            trade = next((trade for trade in result.trades
                          if trade.signal_id == event.signal_id
                          and trade.exit_time == event.timestamp
                          and _exit_event_matches_trade(event, trade)), None)
            if trade is None:
                raise PortfolioCliError("closed-position event has no corresponding trade")
            normalized = normalize_trade(trade, config.slippage_bps / 10_000)
            fill_price = trade.exit_price
            quantity = trade.quantity
            fee = trade.exit_fee
            # A fill row is a per-fill record. Trade-level combined slippage
            # remains in trade_history.csv and summary.json.
            raw_price_value = float(detail.get("raw_price", trade.exit_price))
            slippage = abs(float(trade.exit_price) - raw_price_value) * trade.quantity
        if event.event_type == "ENTRY_FILL":
            raw_price = bars_by_time.get((event.instrument_id, event.timestamp))
            if raw_price is None:
                raise PortfolioCliError("entry fill has no corresponding market bar")
            raw_price = raw_price.open
        else:
            raw_price = detail.get("raw_price")
        decision = decisions_by_identity.get((event.instrument_id, _typed_signal_id(event.signal_id)))
        if event.event_type == "ENTRY_FILL" and decision is None:
            raise PortfolioCliError("entry fill has no corresponding input decision")
        fill_rows.append({
            "timestamp": event.timestamp.isoformat(), "event_type": event.event_type,
            "instrument_id": event.instrument_id, "signal_id": event.signal_id,
            "order_id": event.order_id, "direction": (
                str(getattr(decision.direction, "value", decision.direction))
                if decision is not None else "CLOSE"
            ),
            "raw_price": raw_price, "fill_price": fill_price,
            "quantity": quantity, "fee_usdt": fee, "slippage_usdt": slippage,
        })
    artifacts = {
        "summary.json": _json_bytes(summary),
        "trade_history.csv": _csv_bytes(
            trade_rows,
            ["trade_id", "signal_id", "order_id", "strategy", "instrument_id",
             "side", "entry_time", "exit_time", "entry_price", "exit_price",
             "quantity", "exit_reason", "gross_pnl", "raw_gross_pnl",
             "slippage_cost", "entry_fee", "exit_fee", "fees", "funding_paid",
             "net_pnl", "holding_hours", "raw_accounting_net", "regime",
             "event_type"],
        ),
        "orders.csv": _csv_bytes(
            order_rows, ["timestamp", "event_type", "instrument_id", "signal_id", "order_id", "detail"],
        ),
        "fills.csv": _csv_bytes(
            fill_rows, ["timestamp", "event_type", "instrument_id", "signal_id", "order_id",
                        "direction", "raw_price", "fill_price", "quantity", "fee_usdt", "slippage_usdt"],
        ),
        "position_history.csv": _csv_bytes(
            position_rows, ["timestamp", "position_id", "instrument_id", "strategy_id", "signal_id",
                            "direction", "quantity", "average_entry_price", "mark_price", "stop_price",
                            "notional_usdt", "stop_risk_usdt", "maintenance_margin_usdt",
                            "risk_contribution_fraction"],
        ),
        "instrument_metrics.json": _json_bytes({
            instrument: _finite_metrics(rows)
            for instrument, rows in sorted(per_instrument.items())
        }),
        "cash_ledger.csv": _csv_bytes(
            journal_rows,
            ["schema_version", "entry_id", "event_id", "event_time", "account_id",
             "asset", "entry_type", "amount_usdt", "cash_after_usdt",
             "instrument_id", "source_signal_id", "order_id", "position_id",
             "trade_id", "memo"],
        ),
        "account_history.csv": _csv_bytes(
            account_rows,
            ["timestamp", "cash_usdt", "equity_usdt",
             "available_collateral_usdt", "used_margin_usdt",
             "reserved_margin_usdt", "reserved_collateral_usdt",
             "gross_exposure_usdt", "aggregate_stop_risk_usdt",
             "maintenance_margin_usdt", "margin_utilization",
             "initial_margin_utilization", "safety_state",
             "liquidation_required", "position_count", "pending_order_count",
             "drawdown_fraction"],
        ),
        "event_history.jsonl": event_jsonl,
        "rejections.csv": _csv_bytes(
            rejection_rows,
            ["timestamp", "decision_id", "instrument_id", "strategy_id",
             "signal_id", "reason", "detail"],
        ),
    }
    for name, content in (extra_files or {}).items():
        if not isinstance(name, str) or Path(name).name != name or name in artifacts or name == "manifest.json":
            raise PortfolioCliError("extra report artifact name is invalid or reserved")
        if not isinstance(content, bytes):
            raise PortfolioCliError("extra report artifacts must be immutable bytes")
        artifacts[name] = content
    output_hashes = {
        name: hashlib.sha256(content).hexdigest()
        for name, content in sorted(artifacts.items())
    }
    manifest = {
        "schema_version": REPORT_SCHEMA,
        "run_sha256": result.deterministic_sha256,
        "input_sha256": input_sha,
        "configuration_sha256": configuration_sha,
        "source_commit": source_commit,
        "source_worktree_dirty": source_dirty,
        "source_files_sha256": source_hashes,
        "source_hash_policy": "SHA-256 of source/config/schema bytes with CRLF normalized to LF",
        "input_name": input_name,
        "input_date_range_utc": {
            "start": min(bar.candle.timestamp for bar in bars).astimezone(timezone.utc).isoformat(),
            "end": max(bar.candle.timestamp for bar in bars).astimezone(timezone.utc).isoformat(),
        },
        "raw_bar_count": len(bars),
        "decision_count": len(decisions),
        "methodology": "athena.shared_account_portfolio.v1",
        "allocation_order": [
            "confidence_desc", "instrument_id", "strategy_id", "typed_signal_id",
        ],
        "source_behavior": "explicit_input_only;no_dataset_discovery;no_future_outcomes",
        "files_sha256": output_hashes,
    }
    extra = dict(manifest_extra or {})
    if set(extra) & set(manifest):
        raise PortfolioCliError("extra manifest metadata cannot replace standard provenance")
    manifest.update(extra)
    artifacts["manifest.json"] = _json_bytes(manifest)
    return artifacts


def publish_report_artifacts(output_path: str | Path, artifacts: dict[str, bytes],
                             identity_material: str) -> Path:
    """Publish a complete immutable report using the Phase 8 staging protocol."""
    output = Path(output_path)
    parent = output.parent.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    output = parent / output.name
    if output.exists():
        raise PortfolioCliError("output directory already exists; refusing to overwrite")
    run_key = hashlib.sha256(identity_material.encode("utf-8")).hexdigest()[:16]
    staging = parent / f".{output.name}.staging-{run_key}"
    if staging.exists():
        raise PortfolioCliError("matching staging directory exists; inspect before retrying")
    staging.mkdir()
    for name, content in sorted(artifacts.items()):
        target = staging / name
        target.write_bytes(content)
    try:
        os.rename(staging, output)
    except Exception:
        # A failed publication never touches an existing report. Preserve the
        # unique staging directory so an operator can inspect or remove it.
        raise
    return output


def run_portfolio_cli(input_path: str | Path, output_path: str | Path) -> Path:
    source = Path(input_path)
    output = Path(output_path)
    document, input_sha = _read_input(source)
    config = _load_configuration(document.get("configuration"))
    bars = _load_bars(document["bars"])
    decisions = _load_decisions(document["decisions"])
    config_object = asdict(config)
    config_json = json.loads(_canonical_json(config_object))
    configuration_sha = hashlib.sha256(_canonical_json(config_json)).hexdigest()
    repository_root = Path(__file__).resolve().parent.parent
    source_commit, source_dirty, source_hashes = _source_revision(repository_root)
    result = ConcurrentPortfolioSimulator(config).run(bars, decisions)
    artifacts = _build_artifacts(
        result, config, input_sha, configuration_sha, source_commit, source_dirty,
        source_hashes,
        source.name, bars, decisions,
    )

    return publish_report_artifacts(
        output, artifacts, input_sha + configuration_sha + source_commit,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Athena's deterministic shared-account portfolio simulator.",
    )
    parser.add_argument("--input", required=True, type=Path,
                        help="explicit UTF-8 declarative input JSON")
    parser.add_argument("--output", required=True, type=Path,
                        help="new report directory; existing directories are never overwritten")
    args = parser.parse_args(argv)
    try:
        output = run_portfolio_cli(args.input, args.output)
    except (PortfolioCliError, ValueError, OSError, AssertionError) as exc:
        print(f"portfolio run rejected: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
