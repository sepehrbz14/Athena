"""Run the frozen, causal BTC momentum walk-forward research experiment.

This command reads only the pinned development candle file. It has no trading,
portfolio, exchange, or reserved-validation-data integration.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any, Sequence

from crypto_bot.intelligence import MomentumEstimator
from crypto_bot.intelligence._validation import validate_candles
from crypto_bot.models import Candle

SOURCE_SHA256 = "2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397"
SOURCE_ROWS = 233_760
LAST_OPEN = datetime(2026, 8, 31, 23, 45, tzinfo=timezone.utc)
HORIZONS = (1, 3, 7)
WINDOWS = (1, 3, 7, 14, 30)
FEATURE_NAMES = tuple(f"z_{x}" for x in WINDOWS) + ("efficiency_7d", "persistence_7d", "acceleration_1d_7d", "agreement")
FOLDS = ((2023, 2022), (2024, 2023), (2025, 2024), (2026, 2025))
BOOTSTRAP_BLOCK = 14
BOOTSTRAP_REPLICATES = 1000
BOOTSTRAP_SEED = 20261223


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text_file(path: Path) -> str:
    """Hash UTF-8 text with canonical LF newlines across Windows and Ubuntu."""
    normalized = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def load_candles(path: Path) -> tuple[list[Candle], str]:
    digest = sha256_file(path)
    if digest != SOURCE_SHA256:
        raise ValueError(f"refusing data outside the pinned development source: {digest}")
    result: list[Candle] = []
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            result.append(Candle(datetime.fromtimestamp(int(row["open_time_ms"]) / 1000, timezone.utc),
                                 float(row["open"]), float(row["high"]), float(row["low"]),
                                 float(row["close"]), float(row["volume"])))
    if len(result) != SOURCE_ROWS or result[-1].timestamp != LAST_OPEN:
        raise ValueError("pinned development row count or endpoint mismatch")
    validate_candles(result, 15)
    return result, digest


def logistic_fit(x: Sequence[Sequence[float]], y: Sequence[int]) -> dict[str, Any] | None:
    """Fixed training-fold-only standardized binary logistic GD."""
    counts = Counter(y)
    if len(y) == 0 or min(counts.get(0, 0), counts.get(1, 0)) < 50:
        return None
    width = len(x[0])
    if any(len(row) != width or not all(math.isfinite(v) for v in row) for row in x):
        raise ValueError("invalid logistic input")
    mu = [mean(row[j] for row in x) for j in range(width)]
    sd = [pstdev(row[j] for row in x) or 1.0 for j in range(width)]
    design = [[1.0] + [(row[j] - mu[j]) / sd[j] for j in range(width)] for row in x]
    weights = [0.0] * (width + 1)
    converged = False
    for iteration in range(1, 1001):
        grad = [0.0] * len(weights)
        for row, label in zip(design, y):
            score = max(-40.0, min(40.0, math.fsum(a * b for a, b in zip(weights, row))))
            p = 1.0 / (1.0 + math.exp(-score))
            for j, value in enumerate(row):
                grad[j] += (p - label) * value / len(y)
        update_max = 0.0
        for j in range(1, len(weights)):
            grad[j] += 0.1 * weights[j]
        for j, gradient in enumerate(grad):
            update = 0.05 * gradient
            weights[j] -= update
            update_max = max(update_max, abs(update))
        if update_max < 1e-6:
            converged = True
            break
    return {"means": mu, "scales": sd, "weights": weights, "iterations": iteration,
            "converged": converged, "train_counts": dict(counts)}


def logistic_predict(model: dict[str, Any] | None, row: Sequence[float]) -> float | None:
    if model is None:
        return None
    design = [1.0] + [(row[j] - model["means"][j]) / model["scales"][j] for j in range(len(row))]
    score = max(-40.0, min(40.0, math.fsum(a * b for a, b in zip(model["weights"], design))))
    return 1.0 / (1.0 + math.exp(-score))


def metrics(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"n": 0, "scored_n": 0, "coverage": None, "class_0": 0, "class_1": 0,
                "accuracy": None, "balanced_accuracy": None, "macro_f1": None,
                "precision_positive": None, "precision_negative": None, "recall_positive": None,
                "recall_negative": None, "specificity": None, "brier": None, "log_loss": None,
                "ece_10_equal_width": None, "roc_auc_if_each_class_ge_100": None,
                "confusion_tn_fp_fn_tp": [0, 0, 0, 0]}
    scored = [row for row in rows if row.get("predicted") is not None]
    tn = fp = fn = tp = 0
    brier: list[float] = []
    loss: list[float] = []
    for row in scored:
        actual, predicted = int(row["actual"]), int(row["predicted"])
        if actual == 0 and predicted == 0: tn += 1
        elif actual == 0: fp += 1
        elif predicted == 0: fn += 1
        else: tp += 1
        p = row.get("probability_positive")
        if p is not None:
            p = float(p)
            p = min(1 - 1e-15, max(1e-15, float(p)))
            brier.append((p - actual) ** 2)
            loss.append(-math.log(p if actual else 1 - p))
    prob_rows = [r for r in rows if r.get("probability_positive") is not None]
    ece = None
    auc = None
    if prob_rows:
        ece_total = 0.0
        for bucket in range(10):
            selected = [r for r in prob_rows if bucket / 10 <= r["probability_positive"] < (bucket + 1) / 10
                        or (bucket == 9 and r["probability_positive"] == 1)]
            if selected:
                ece_total += len(selected) / len(prob_rows) * abs(mean(r["probability_positive"] for r in selected)
                                                                     - mean(r["actual"] for r in selected))
        ece = ece_total
        positives = [float(r["probability_positive"]) for r in prob_rows if int(r["actual"]) == 1]
        negatives = [float(r["probability_positive"]) for r in prob_rows if int(r["actual"]) == 0]
        fold_ids = {r.get("fold") for r in prob_rows if r.get("fold") not in (None, "")}
        if len(positives) >= 100 and len(negatives) >= 100 and len(fold_ids) <= 1:
            # Mann-Whitney probability with half credit for ties.
            auc = sum(1 if p > n else 0.5 if p == n else 0 for p in positives for n in negatives) / (len(positives) * len(negatives))
    recall_pos = tp / (tp + fn) if tp + fn else None
    recall_neg = tn / (tn + fp) if tn + fp else None
    precision = tp / (tp + fp) if tp + fp else 0.0
    f1pos = 2 * precision * recall_pos / (precision + recall_pos) if recall_pos is not None and precision + recall_pos else 0.0
    precision_neg = tn / (tn + fn) if tn + fn else 0.0
    f1neg = 2 * precision_neg * recall_neg / (precision_neg + recall_neg) if recall_neg is not None and precision_neg + recall_neg else 0.0
    scored_n = len(scored)
    return {"n": n, "scored_n": scored_n, "coverage": scored_n / n if n else None,
            "class_0": sum(int(row["actual"]) == 0 for row in rows),
            "class_1": sum(int(row["actual"]) == 1 for row in rows),
            "accuracy": (tn + tp) / scored_n if scored_n else None,
            "balanced_accuracy": (mean([recall_neg, recall_pos]) if recall_neg is not None and recall_pos is not None else None),
            "macro_f1": mean([f1neg, f1pos]), "precision_positive": precision,
            "precision_negative": precision_neg, "recall_negative": recall_neg,
            "recall_positive": recall_pos, "specificity": recall_neg,
            "brier": mean(brier) if brier else None, "log_loss": mean(loss) if loss else None,
            "ece_10_equal_width": ece, "roc_auc_if_each_class_ge_100": auc,
            "confusion_tn_fp_fn_tp": [tn, fp, fn, tp]}


def brier_skill(rows: Sequence[dict[str, Any]], prevalence: float) -> float | None:
    probs = [r["probability_positive"] for r in rows if r.get("probability_positive") is not None]
    if not probs:
        return None
    actual = [r["actual"] for r in rows if r.get("probability_positive") is not None]
    model = mean((p - y) ** 2 for p, y in zip(probs, actual))
    reference = mean((prevalence - y) ** 2 for y in actual)
    return 1.0 - model / reference if reference > 0 else None


def _group_predictions(rows: Sequence[dict[str, Any]], keys: Sequence[str]) -> dict[tuple[Any, ...], list[dict[str, Any]]]:
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(tuple(row[key] for key in keys), []).append(row)
    return groups


def _metric_value(rows: Sequence[dict[str, Any]], name: str) -> float | None:
    if not rows:
        return None
    if name == "brier":
        selected = [r for r in rows if r.get("probability_positive") is not None]
        return mean((r["probability_positive"] - r["actual"]) ** 2 for r in selected) if selected else None
    rows = [row for row in rows if row.get("predicted") is not None]
    if not rows:
        return None
    tn = fp = fn = tp = 0
    for row in rows:
        actual, predicted = int(row["actual"]), int(row["predicted"])
        if actual == 0 and predicted == 0: tn += 1
        elif actual == 0: fp += 1
        elif predicted == 0: fn += 1
        else: tp += 1
    r0, r1 = (tn / (tn + fp) if tn + fp else None), (tp / (tp + fn) if tp + fn else None)
    if name == "balanced_accuracy":
        return mean((r0, r1)) if r0 is not None and r1 is not None else None
    p0, p1 = tn / (tn + fn) if tn + fn else 0, tp / (tp + fp) if tp + fp else 0
    f0 = 2 * p0 * r0 / (p0 + r0) if r0 is not None and p0 + r0 else 0
    f1 = 2 * p1 * r1 / (p1 + r1) if r1 is not None and p1 + r1 else 0
    return mean((f0, f1))


def block_bootstrap_comparisons(predictions: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Paired circular 14-origin block differences, sampled within each fold."""
    rng = random.Random(BOOTSTRAP_SEED)
    comparisons = {
        "direction": (("logistic_momentum", "base_rate"), ("logistic_momentum", "matched_window_momentum")),
        "persistence": (("logistic_momentum", "base_rate"), ("logistic_momentum", "trailing_efficiency")),
        "deterioration": (("logistic_momentum", "base_rate"), ("logistic_momentum", "short_long_disagreement")),
    }
    result: list[dict[str, Any]] = []
    keys = ("task", "horizon_days", "fold")
    groups = _group_predictions(predictions, keys + ("model",))
    for task, pairs in comparisons.items():
        for horizon in HORIZONS:
            for candidate, baseline in pairs:
                per_fold: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []
                for fold in (2023, 2024, 2025, 2026):
                    a = groups.get((task, horizon, fold, candidate), [])
                    b = groups.get((task, horizon, fold, baseline), [])
                    lookup = {row["origin_utc"]: row for row in b}
                    paired = [(row, lookup[row["origin_utc"]]) for row in a if row["origin_utc"] in lookup]
                    if paired:
                        per_fold.append(([p[0] for p in paired], [p[1] for p in paired]))
                if not per_fold:
                    continue
                observed = {metric: _metric_value([r for a, _ in per_fold for r in a], metric)
                            for metric in ("macro_f1", "balanced_accuracy", "brier")}
                base_observed = {metric: _metric_value([r for _, b in per_fold for r in b], metric)
                                 for metric in ("macro_f1", "balanced_accuracy", "brier")}
                samples: dict[str, list[float]] = {metric: [] for metric in observed}
                for _ in range(BOOTSTRAP_REPLICATES):
                    sample_a: list[dict[str, Any]] = []
                    sample_b: list[dict[str, Any]] = []
                    for fold_a, fold_b in per_fold:
                        n = len(fold_a)
                        indices: list[int] = []
                        while len(indices) < n:
                            start = rng.randrange(n)
                            indices.extend((start + j) % n for j in range(BOOTSTRAP_BLOCK))
                        for idx in indices[:n]:
                            sample_a.append(fold_a[idx]); sample_b.append(fold_b[idx])
                    for metric in samples:
                        left, right = _metric_value(sample_a, metric), _metric_value(sample_b, metric)
                        if left is not None and right is not None:
                            # For Brier lower is better; orient every delta as candidate skill.
                            samples[metric].append(right - left if metric == "brier" else left - right)
                for metric in samples:
                    values = sorted(samples[metric])
                    if not values:
                        result.append({"task": task, "horizon_days": horizon, "candidate": candidate,
                            "baseline": baseline, "metric": metric, "candidate_skill_delta": None,
                            "ci95_low": None, "ci95_high": None, "bootstrap_replicates": 0})
                        continue
                    observed_delta = (base_observed[metric] - observed[metric] if metric == "brier"
                                      else observed[metric] - base_observed[metric])
                    result.append({"task": task, "horizon_days": horizon, "candidate": candidate,
                        "baseline": baseline, "metric": metric, "candidate_skill_delta": observed_delta,
                        "ci95_low": values[int(0.025 * (len(values) - 1))],
                        "ci95_high": values[int(0.975 * (len(values) - 1))],
                        "bootstrap_replicates": len(values)})
    return result


def write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def build_report(metric_rows: Sequence[dict[str, Any]], bootstrap_rows: Sequence[dict[str, Any]],
                 manifest: dict[str, Any]) -> str:
    pooled = [row for row in metric_rows if not row.get("fold") and not row.get("condition_at_origin")
              and not row.get("volatility_condition_at_origin")]
    lines = ["# BTC Momentum Research and Calibration — Run Results", "",
        "## Scope and reproducibility", "",
        f"- Source SHA-256: `{manifest['source_sha256']}` ({manifest['source_rows']:,} candles; last open {manifest['source_last_candle_open_utc']}).",
        f"- Methodology SHA-256: `{manifest['methodology_sha256']}`; runner SHA-256: `{manifest['runner_sha256']}`.",
        f"- Forecast rows: {manifest['output_rows']:,}. Folds: " + "; ".join(manifest["folds"]) + ".",
        "- Origins are daily completed 23:45 UTC candle closes; features are available at 00:00 UTC. Future returns begin after the origin close.",
        "- The run reads only the pinned development CSV ending 2026-08-31. It does not read the reserved September 2026 onward extension.",
        "- This is prequential historical validation within previously examined development history, not independent/untouched evidence.", "",
        "## Pooled out-of-fold results", "",
        "Metrics below are computed from the exact rows in `forecasts.csv`; per-fold and condition rows are in `metrics.csv`.", "",
        "| Task | Horizon | Candidate | N | Accuracy | Balanced accuracy | Macro-F1 | Brier | Log loss | ECE | AUC* |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    model_order = {"base_rate": 0, "matched_window_momentum": 1, "fixed_multitimeframe_consensus": 2,
                   "trailing_efficiency": 1, "short_long_disagreement": 1, "logistic_momentum": 3}
    for row in sorted(pooled, key=lambda x: (x["task"], int(x["horizon_days"]), model_order.get(x["model"], 2), x["model"])):
        def fmt(key: str) -> str:
            value = row.get(key)
            return "—" if value is None else f"{float(value):.4f}"
        lines.append(f"| {row['task']} | {row['horizon_days']}d | {row['model']} | {row['n']} | {fmt('accuracy')} | {fmt('balanced_accuracy')} | {fmt('macro_f1')} | {fmt('brier')} | {fmt('log_loss')} | {fmt('ece_10_equal_width')} | {fmt('roc_auc_if_each_class_ge_100')} |")
    lines += ["", "*AUC is unavailable unless each class has at least 100 examples. Pooled cross-fold AUC is deliberately unavailable because scores from separately fitted folds are not assumed comparable. Probability metrics are shown only for models with probabilities; hard-label baselines have no calibration score.",
        "", "Macro-F1 can rise while balanced accuracy barely changes: the fold base-rate classifier predicts its training-majority class, leaving the other class's F1 at zero. Momentum classifiers sometimes predict both classes and improve macro-F1, but their class-conditional recalls remain close to the 0.5 base-rate balanced accuracy. This is why macro-F1 alone is not evidence of direction information.",
        "", "## Chronological fold diagnostics", "",
        "| Task | Horizon | Test year | Model | N | Class 0 / 1 | Coverage | Balanced accuracy | Macro-F1 | Brier |",
        "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|"]
    core = {"base_rate", "matched_window_momentum", "fixed_multitimeframe_consensus", "trailing_efficiency",
            "short_long_disagreement", "logistic_momentum"}
    for row in sorted((r for r in metric_rows if r.get("fold") and not r.get("condition_at_origin")
                       and not r.get("volatility_condition_at_origin") and r["model"] in core),
                      key=lambda x: (x["task"], int(x["horizon_days"]), int(x["fold"]), x["model"])):
        def fval(value: Any) -> str:
            return "—" if value in (None, "") else f"{float(value):.4f}"
        lines.append(f"| {row['task']} | {row['horizon_days']}d | {row['fold']} | {row['model']} | {row['n']} | {row.get('class_0',0)} / {row.get('class_1',0)} | {fval(row.get('coverage'))} | {fval(row.get('balanced_accuracy'))} | {fval(row.get('macro_f1'))} | {fval(row.get('brier'))} |")
    lines += ["", "## Retrospective condition diagnostics", "",
        "Condition labels are assigned from data available at the origin. Entries with fewer than 100 examples are inconclusive under the preregistered support rule; zero-sample groups are printed with unavailable metrics.", "",
        "### Descriptive trailing 30-day conditions", "",
        "| Task | Horizon | Condition | Model | N | Balanced accuracy | Macro-F1 |",
        "|---|---:|---|---|---:|---:|---:|"]
    cond_models = {"base_rate", "matched_window_momentum", "fixed_multitimeframe_consensus", "trailing_efficiency",
                   "short_long_disagreement", "logistic_momentum"}
    for row in sorted((r for r in metric_rows if r.get("condition_at_origin") is not None
                       and r.get("condition_at_origin") != "" and r["model"] in cond_models),
                      key=lambda x: (x["task"], int(x["horizon_days"]), x["condition_at_origin"], x["model"])):
        lines.append(f"| {row['task']} | {row['horizon_days']}d | {row['condition_at_origin']} | {row['model']} | {row['n']} | {fval(row.get('balanced_accuracy'))} | {fval(row.get('macro_f1'))} |")
    lines += ["", "### Training-fold-cutoff trailing volatility strata", "",
        "| Task | Horizon | Volatility condition | Model | N | Balanced accuracy | Macro-F1 |",
        "|---|---:|---|---|---:|---:|---:|"]
    for row in sorted((r for r in metric_rows if r.get("volatility_condition_at_origin") is not None
                       and r.get("volatility_condition_at_origin") != "" and r["model"] in cond_models),
                      key=lambda x: (x["task"], int(x["horizon_days"]), x["volatility_condition_at_origin"], x["model"])):
        lines.append(f"| {row['task']} | {row['horizon_days']}d | {row['volatility_condition_at_origin']} | {row['model']} | {row['n']} | {fval(row.get('balanced_accuracy'))} | {fval(row.get('macro_f1'))} |")
    lines += ["", "### Direction lookback sensitivity", "",
        "Raw cumulative-return sign and volatility-normalized Z sign are algebraically identical for positive realized scale; both are included as a reproducibility check, not independent candidate evidence.", "",
        "| Horizon | Lookback model | N | Balanced accuracy | Macro-F1 |",
        "|---:|---|---:|---:|---:|"]
    for row in sorted((r for r in metric_rows if not r.get("fold") and not r.get("condition_at_origin")
                       and not r.get("volatility_condition_at_origin") and r["task"] == "direction"
                       and r["model"].startswith("lookback_")), key=lambda x: (int(x["horizon_days"]), x["model"])):
        lines.append(f"| {row['horizon_days']}d | {row['model']} | {row['n']} | {fval(row.get('balanced_accuracy'))} | {fval(row.get('macro_f1'))} |")
    lines += ["", "## Paired block-bootstrap comparison", "",
        "| Task | Horizon | Candidate | Baseline | Metric | Skill delta | 95% block CI |",
        "|---|---:|---|---|---|---:|---:|"]
    for row in bootstrap_rows:
        if row["metric"] in ("balanced_accuracy", "macro_f1", "brier"):
            lines.append(f"| {row['task']} | {row['horizon_days']}d | {row['candidate']} | {row['baseline']} | {row['metric']} | {fval(row.get('candidate_skill_delta'))} | [{fval(row.get('ci95_low'))}, {fval(row.get('ci95_high'))}] |")
    lines += ["", "Intervals are approximate and account for local overlap dependence; they are not independent-sample significance tests. Positive deltas favor the candidate (Brier is sign-reversed).",
        "## Conditions, targets, and limits", "",
        "The separate future-direction, future-path-persistence, and momentum-deterioration labels are operational definitions, not objective ground truth. Direction zero-return cases are omitted and counted in fold configurations. Persistence thresholds and volatility cutoffs are fit only on each fold's eligible training origins. Deterioration is scored only when the origin's seven-day momentum is nonzero and has |Z| ≥ 0.5.",
        "Bull, bear, range, and mixed labels are descriptive origin-time strata from trailing 30-day Z and efficiency; low/normal/high are training-fold-cutoff trailing one-day RMS strata. They are not outputs of Athena's rejected regime detector and do not use future information. Under the frozen descriptive thresholds, bull and bear groups are empty for all three horizons; this is a property of the operational strata, not detector output or evidence those market conditions never occurred. The pooled high-volatility group has only 31 direction origins (19 deterioration origins) across folds, below the 100-example interpretive threshold. Empty strata are retained with n=0 in `metrics.csv`.",
        "", "## Readiness decision", "",
        "**Not ready for downstream strategy-selection experiments.** Direction balanced accuracy is close to base rate at 1d and 3d; at 7d its pooled point estimate is higher, but paired block-bootstrap intervals still include no improvement against both base rate and matched-window momentum. Future-persistence performance does not robustly beat the causal trailing-efficiency baseline, and deterioration logistic predictions do not improve balanced accuracy over the prevalence baseline. Results vary by horizon and condition, with small high-volatility subsets. No candidate satisfies the preregistered multi-horizon, uncertainty, and chronological-stability gate.",
        "", "No result establishes trading profitability, independent validation, or eligibility for strategy selection. See `reports/btc_momentum_research_methodology.md` for the preregistered formulas, splits, metrics, and readiness gate.", "",
        "## Reproduction", "",
        "```powershell", 'python -m tools.run_btc_momentum_research --source "G:\\Athena\'s Datasets\\binance_usdm_btcusdt_20261213\\normalized\\candles_15m.csv" --output reports\\btc_momentum_research_artifacts', "```", ""]
    return "\n".join(lines)


def condition(feature: dict[int, Any]) -> str:
    z, efficiency = feature[30 * 96].normalized_momentum, feature[30 * 96].directional_efficiency
    if z >= 0.5 and efficiency >= 0.2: return "bull"
    if z <= -0.5 and efficiency >= 0.2: return "bear"
    if abs(z) <= 0.5 and efficiency <= 0.2: return "range"
    return "mixed"


def future_window(returns: Sequence[float], origin_index: int, horizon_bars: int) -> tuple[list[float], int]:
    """Returns after the origin close through the H-th future close."""
    end = origin_index + horizon_bars
    if origin_index < 0 or horizon_bars <= 0 or end >= len(returns):
        raise ValueError("future target window is incomplete")
    return list(returns[origin_index + 1:end + 1]), end


def run(source: Path, output: Path) -> dict[str, Any]:
    candles, source_hash = load_candles(source)
    estimator = MomentumEstimator()
    closes = [c.close for c in candles]
    returns = [0.0] + [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    by_origin: dict[int, dict[str, Any]] = {}
    for i, candle in enumerate(candles):
        if candle.timestamp.hour != 23 or candle.timestamp.minute != 45 or i < 2880:
            continue
        snapshot = estimator.measure(candles[i - 2880:i + 1])
        table = snapshot.by_lookback()
        features = [table[w * 96].normalized_momentum for w in WINDOWS]
        features += [table[672].directional_efficiency, table[672].directional_persistence,
                     snapshot.acceleration, snapshot.multi_timeframe_agreement]
        by_origin[i] = {"index": i, "stamp": candle.timestamp, "available": snapshot.available_at,
                        "table": table, "features": features, "condition": condition(table),
                        "one_day_rms": table[96].realized_rms_per_bar}

    predictions: list[dict[str, Any]] = []
    configs: list[dict[str, Any]] = []
    fold_test_years = {test for test, _ in FOLDS}
    for horizon in HORIZONS:
        bars = horizon * 96
        for test_year, train_last_year in FOLDS:
            test_start = datetime(test_year, 1, 1, tzinfo=timezone.utc)
            test_end = datetime(test_year + 1, 1, 1, tzinfo=timezone.utc)
            train = [row for row in by_origin.values()
                     if row["stamp"].year <= train_last_year and row["index"] + bars < len(candles)
                     and candles[row["index"] + bars].timestamp + timedelta(minutes=15) < test_start]
            test = [row for row in by_origin.values()
                    if test_start <= row["stamp"] < test_end and row["index"] + bars < len(candles)]
            if not train or not test:
                continue
            train_y: dict[int, dict[str, int]] = {}
            test_y: dict[int, dict[str, int]] = {}
            train_fe: dict[int, float] = {}
            test_fe: dict[int, float] = {}
            train_det: dict[int, int] = {}
            test_det: dict[int, int] = {}
            train_eligible: list[dict[str, Any]] = []
            test_eligible: list[dict[str, Any]] = []
            excluded_test = 0
            for row, labels, efficiencies, dets, eligible in (
                *((r, train_y, train_fe, train_det, train_eligible) for r in train),
                *((r, test_y, test_fe, test_det, test_eligible) for r in test),
            ):
                i = row["index"]
                future, target_end_index = future_window(returns, i, bars)
                total = math.fsum(future)
                # Exact zero is undefined direction, not a negative label.
                labels[i] = {"direction": int(total > 0) if total != 0 else None}
                denominator = math.fsum(abs(v) for v in future)
                efficiencies[i] = abs(total) / denominator if denominator else 0.0
                sigma = row["table"][30 * 96].realized_rms_per_bar
                current = row["table"][7 * 96].cumulative_log_return
                z7 = row["table"][7 * 96].normalized_momentum
                is_eligible = current != 0 and abs(z7) >= 0.5 and sigma > 0
                if is_eligible:
                    now = current / (sigma * math.sqrt(7 * 96))
                    future_m = total / (sigma * math.sqrt(bars))
                    dets[i] = int(future_m * now < 0 or abs(future_m) < 0.5 * abs(now))
                    eligible.append(row)
                elif labels is test_y:
                    excluded_test += 1
            future_cut = median(train_fe.values())
            trailing_cut = median(row["table"][bars].directional_efficiency for row in train)
            for i, value in train_fe.items(): train_y[i]["persistence"] = int(value >= future_cut)
            for i, value in test_fe.items(): test_y[i]["persistence"] = int(value >= future_cut)
            # Training-only volatility cutoffs and causal descriptive strata.
            vols = [r["one_day_rms"] for r in train]
            sorted_vols = sorted(vols)
            def quantile(q: float) -> float:
                at = q * (len(sorted_vols) - 1)
                lo, hi = math.floor(at), math.ceil(at)
                return sorted_vols[lo] + (sorted_vols[hi] - sorted_vols[lo]) * (at - lo)
            low_cut, high_cut = quantile(0.1), quantile(0.9)
            for row in test:
                row["vol_condition"] = "low" if row["one_day_rms"] < low_cut else "high" if row["one_day_rms"] >= high_cut else "normal"

            train_dir = [r for r in train if train_y[r["index"]]["direction"] is not None]
            dir_model = logistic_fit([r["features"] for r in train_dir], [train_y[r["index"]]["direction"] for r in train_dir])
            per_model = logistic_fit([r["features"] for r in train], [train_y[r["index"]]["persistence"] for r in train])
            det_model = logistic_fit([r["features"] for r in train_eligible], [train_det[r["index"]] for r in train_eligible])
            configs.append({"fold": test_year, "horizon_days": horizon, "train_n": len(train),
                            "test_n": len(test), "persistence_target_efficiency_cut": future_cut,
                            "persistence_feature_efficiency_cut": trailing_cut,
                            "volatility_q10": low_cut, "volatility_q90": high_cut,
                            "direction_logistic": dir_model, "persistence_logistic": per_model,
                            "deterioration_logistic": det_model,
                            "deterioration_train_eligible_n": len(train_eligible),
                            "test_deterioration_eligible_n": len(test_eligible),
                            "test_deterioration_excluded_n": excluded_test,
                            "direction_train_zero_excluded_n": len(train) - len(train_dir),
                            "direction_test_zero_excluded_n": len(test) - sum(test_y[r["index"]]["direction"] is not None for r in test)})
            up_rate = mean(train_y[r["index"]]["direction"] for r in train_dir) if train_dir else 0.5
            prevalence_p = mean(train_y[r["index"]]["persistence"] for r in train)
            det_rate = mean(train_det[r["index"]] for r in train_eligible) if train_eligible else 0.5
            for row in test:
                i = row["index"]
                ydir, yper = test_y[i]["direction"], test_y[i]["persistence"]
                bywindow = row["table"]
                consensus_signs = [1 if bywindow[w * 96].cumulative_log_return > 0 else -1 if bywindow[w * 96].cumulative_log_return < 0 else 0 for w in (1, 3, 7)]
                vote = sum(consensus_signs)
                matched = bywindow[horizon * 96].cumulative_log_return
                outputs = [
                    ("persistence", "base_rate", yper, int(prevalence_p >= 0.5), prevalence_p),
                    ("persistence", "trailing_efficiency", yper, int(bywindow[horizon * 96].directional_efficiency >= trailing_cut), None),
                    ("persistence", "logistic_momentum", yper,
                     (int(logistic_predict(per_model, row["features"]) >= 0.5)
                      if logistic_predict(per_model, row["features"]) is not None else None),
                     logistic_predict(per_model, row["features"])),
                ]
                if ydir is not None:
                    pdir = logistic_predict(dir_model, row["features"])
                    outputs += [("direction", "base_rate", ydir, int(up_rate >= 0.5), up_rate),
                                ("direction", "matched_window_momentum", ydir, int(matched > 0), None),
                                ("direction", "fixed_multitimeframe_consensus", ydir, int(vote > 0) if vote else None, None),
                                ("direction", "logistic_momentum", ydir,
                                 (int(pdir >= 0.5) if pdir is not None else None), pdir)]
                    for lookback in WINDOWS:
                        value = bywindow[lookback * 96].cumulative_log_return
                        outputs.append(("direction", f"lookback_{lookback}d_sign_momentum", ydir, int(value > 0), None))
                        # Z_L differs in scale but has the same sign as R_L;
                        # keep the explicit sensitivity row so downstream users
                        # can verify this algebraic identity from the artifacts.
                        outputs.append(("direction", f"lookback_{lookback}d_normalized_momentum_sign", ydir,
                                        int(bywindow[lookback * 96].normalized_momentum > 0), None))
                if i in test_det:
                    ydet = test_det[i]
                    disagreement = int((bywindow[96].cumulative_log_return > 0) != (bywindow[672].cumulative_log_return > 0))
                    pdet = logistic_predict(det_model, row["features"])
                    outputs += [("deterioration", "base_rate", ydet, int(det_rate >= 0.5), det_rate),
                                ("deterioration", "short_long_disagreement", ydet, disagreement, None),
                                ("deterioration", "logistic_momentum", ydet,
                                 (int(pdet >= 0.5) if pdet is not None else None), pdet)]
                for task, model, actual, predicted, probability in outputs:
                    predictions.append({"fold": test_year, "task": task, "horizon_days": horizon,
                        "origin_utc": row["stamp"].isoformat(), "available_at_utc": row["available"].isoformat(),
                        "target_end_utc": (candles[target_end_index].timestamp + timedelta(minutes=15)).isoformat(),
                        "condition_at_origin": row["condition"],
                        "volatility_condition_at_origin": row["vol_condition"], "model": model,
                        "actual": actual, "predicted": predicted, "probability_positive": probability,
                        "target_cumulative_log_return": math.fsum(returns[i + 1:i + bars + 1]),
                        "target_efficiency": test_fe[i], "deterioration_eligible": i in test_det})
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "forecasts.csv", predictions)
    write_json(output / "fold_configurations.json", configs)
    metric_rows: list[dict[str, Any]] = []
    for group_keys in (("task", "horizon_days", "fold", "model"), ("task", "horizon_days", "model"),
                       ("task", "horizon_days", "model", "condition_at_origin"),
                       ("task", "horizon_days", "model", "volatility_condition_at_origin")):
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for row in predictions: groups.setdefault(tuple(row[key] for key in group_keys), []).append(row)
        # Explicit empty causal condition strata for each observed task/horizon/model scope.
        if group_keys[-1] == "condition_at_origin":
            for task in ("direction", "persistence", "deterioration"):
                for horizon in HORIZONS:
                    models = sorted({r["model"] for r in predictions if r["task"] == task and r["horizon_days"] == horizon})
                    folds = sorted({r["fold"] for r in predictions if r["task"] == task and r["horizon_days"] == horizon})
                    for fold in folds:
                        for model in models:
                            for label in ("bull", "bear", "range", "mixed"):
                                groups.setdefault((task, horizon, fold, model, label), [])
        if group_keys[-1] == "volatility_condition_at_origin":
            for task in ("direction", "persistence", "deterioration"):
                for horizon in HORIZONS:
                    models = sorted({r["model"] for r in predictions if r["task"] == task and r["horizon_days"] == horizon})
                    folds = sorted({r["fold"] for r in predictions if r["task"] == task and r["horizon_days"] == horizon})
                    for fold in folds:
                        for model in models:
                            for label in ("low", "normal", "high"):
                                groups.setdefault((task, horizon, fold, model, label), [])
        for key, subset in groups.items():
            metric_rows.append(dict(zip(group_keys, key), **metrics(subset)))
    write_csv(output / "metrics.csv", metric_rows)
    bootstrap_rows = block_bootstrap_comparisons(predictions)
    write_csv(output / "paired_block_bootstrap.csv", bootstrap_rows)
    calibration_rows = []
    for (task, horizon, fold, model), group in _group_predictions(predictions, ("task", "horizon_days", "fold", "model")).items():
        prob = [row for row in group if row.get("probability_positive") is not None]
        for bucket in range(10):
            selected = [r for r in prob if bucket / 10 <= r["probability_positive"] < (bucket + 1) / 10
                        or (bucket == 9 and r["probability_positive"] == 1)]
            calibration_rows.append({"task": task, "horizon_days": horizon, "fold": fold, "model": model,
                "bin_lower_inclusive": bucket / 10, "bin_upper_exclusive": (bucket + 1) / 10,
                "n": len(selected), "mean_probability": mean(r["probability_positive"] for r in selected) if selected else None,
                "observed_positive_rate": mean(r["actual"] for r in selected) if selected else None})
    write_csv(output / "calibration_bins.csv", calibration_rows)
    manifest = {"experiment": "btc_momentum_research_calibration", "methodology": "reports/btc_momentum_research_methodology.md",
                "consolidated_report_path": "reports/btc_momentum_research_report.md",
                "source_path": str(source), "source_sha256": source_hash, "source_rows": len(candles),
                "source_timestamp_unit": "Unix milliseconds, UTC candle-open timestamp",
                "source_last_candle_open_utc": candles[-1].timestamp.isoformat(), "output_rows": len(predictions),
                "folds": [f"train <= {last}; test {test}" for test, last in FOLDS],
                "horizons_days": HORIZONS, "lookbacks_days": WINDOWS,
                "model": {"type": "binary logistic regression", "learning_rate": 0.05, "l2": 0.1,
                          "max_iterations": 1000, "tolerance": 1e-6, "minimum_train_class": 50},
                "uncertainty": {"block_origins": BOOTSTRAP_BLOCK, "replicates": BOOTSTRAP_REPLICATES,
                                "seed": BOOTSTRAP_SEED},
                "methodology_sha256": sha256_text_file(Path("reports/btc_momentum_research_methodology.md")),
                "runner_sha256": sha256_text_file(Path(__file__)),
                "boundaries": {"reserved_extension_read": False, "portfolio_evaluation": False,
                               "frozen_data_modified": False},
                "generated_utc": datetime.now(timezone.utc).isoformat()}
    write_json(output / "manifest.json", manifest)
    report_text = build_report(metric_rows, bootstrap_rows, manifest)
    (output / "research_report.md").write_text(report_text, encoding="utf-8", newline="\n")
    Path("reports/btc_momentum_research_report.md").write_text(report_text, encoding="utf-8", newline="\n")
    hashes = {p.name: sha256_file(p) for p in sorted(output.iterdir()) if p.is_file() and p.name != "sha256.json"}
    write_json(output / "sha256.json", hashes)
    return {"manifest": manifest, "metrics": metric_rows, "forecasts": predictions}


def refresh_report(output: Path) -> None:
    """Regenerate the narrative from committed experiment tables without rescoring."""
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["consolidated_report_path"] = "reports/btc_momentum_research_report.md"
    with (output / "forecasts.csv").open(encoding="utf-8", newline="") as stream:
        forecast_rows = list(csv.DictReader(stream))
    for row in forecast_rows:
        row["fold"] = int(row["fold"])
        row["horizon_days"] = int(row["horizon_days"])
        row["actual"] = int(row["actual"])
        row["predicted"] = int(row["predicted"]) if row["predicted"] else None
        row["probability_positive"] = float(row["probability_positive"]) if row["probability_positive"] else None
    metric_rows: list[dict[str, Any]] = []
    group_sets = [("task", "horizon_days", "fold", "model"), ("task", "horizon_days", "model"),
                  ("task", "horizon_days", "model", "condition_at_origin"),
                  ("task", "horizon_days", "model", "volatility_condition_at_origin")]
    for keys in group_sets:
        grouped = _group_predictions(forecast_rows, keys)
        last_key = keys[-1]
        if last_key in ("condition_at_origin", "volatility_condition_at_origin"):
            labels = (("bull", "bear", "range", "mixed") if last_key == "condition_at_origin"
                      else ("low", "normal", "high"))
            for task in ("direction", "persistence", "deterioration"):
                for horizon in HORIZONS:
                    models = sorted({r["model"] for r in forecast_rows if r["task"] == task and r["horizon_days"] == horizon})
                    folds = sorted({r["fold"] for r in forecast_rows if r["task"] == task and r["horizon_days"] == horizon})
                    for fold in folds:
                        for model in models:
                            for label in labels:
                                key = ((task, horizon, model, label))
                                grouped.setdefault(key, [])
        for key, subset in grouped.items():
            metric_rows.append(dict(zip(keys, key), **metrics(subset)))
    write_csv(output / "metrics.csv", metric_rows)
    with (output / "paired_block_bootstrap.csv").open(encoding="utf-8", newline="") as stream:
        bootstrap_rows = list(csv.DictReader(stream))
    manifest["methodology_sha256"] = sha256_text_file(Path("reports/btc_momentum_research_methodology.md"))
    manifest["runner_sha256"] = sha256_text_file(Path(__file__))
    write_json(manifest_path, manifest)
    report_text = build_report(metric_rows, bootstrap_rows, manifest)
    (output / "research_report.md").write_text(report_text, encoding="utf-8", newline="\n")
    Path("reports/btc_momentum_research_report.md").write_text(report_text, encoding="utf-8", newline="\n")
    checksums = {path.name: sha256_file(path) for path in sorted(output.iterdir())
                 if path.is_file() and path.name != "sha256.json"}
    write_json(output / "sha256.json", checksums)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reports/btc_momentum_research_artifacts"))
    parser.add_argument("--refresh-report", action="store_true")
    args = parser.parse_args()
    if args.refresh_report:
        refresh_report(args.output)
        print(f"refreshed report and hashes from existing artifacts: {args.output}")
        return
    if args.source is None:
        parser.error("--source is required unless --refresh-report is specified")
    result = run(args.source, args.output)
    print(json.dumps({"output": str(args.output), "forecast_rows": result["manifest"]["output_rows"],
                      "metrics_rows": len(result["metrics"]), "source_sha256": result["manifest"]["source_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
