"""Run frozen, causal BTC trend description and prediction research."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, pstdev
from typing import Iterable, Sequence

from crypto_bot.intelligence import RegimeDetector, RegimeState, TrendConfig, TrendDetector, TrendFeatures, TrendState
from crypto_bot.intelligence._validation import validate_candles
from crypto_bot.models import Candle

EXPECTED_SOURCE_SHA256 = "2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397"
MAX_SOURCE_OPEN_UTC = datetime(2026, 8, 31, 23, 45, tzinfo=timezone.utc)
CLASSES = ("bull", "bear", "sideways")
HORIZONS_DAYS = (1, 3, 7)
FEATURE_NAMES = tuple(TrendFeatures.__dataclass_fields__)[2:]
BOOTSTRAP_BLOCK = 14
BOOTSTRAP_REPLICATES = 500
BOOTSTRAP_SEED = 20261222
MIN_TRAIN_CLASS = 50


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_official_development_candles(path: Path) -> tuple[list[Candle], str]:
    digest = sha256_file(path)
    if digest != EXPECTED_SOURCE_SHA256:
        raise ValueError(f"refusing non-frozen or reserved input: source SHA-256 {digest}")
    candles = []
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            stamp = int(row["open_time_ms"])
            candle = Candle(
                timestamp=datetime.fromtimestamp(stamp / 1000, tz=timezone.utc),
                open=float(row["open"]), high=float(row["high"]), low=float(row["low"]),
                close=float(row["close"]), volume=float(row["volume"]),
            )
            candles.append(candle)
    if len(candles) != 233_760:
        raise ValueError(f"expected frozen development rows, got {len(candles)}")
    if candles[-1].timestamp != MAX_SOURCE_OPEN_UTC:
        raise ValueError(f"development data must end at {MAX_SOURCE_OPEN_UTC.isoformat()}")
    validate_candles(candles, 15)
    return candles, digest


def feature_at(candles: Sequence[Candle], index: int, config: TrendConfig | None = None) -> TrendFeatures:
    cfg = config or TrendConfig()
    start = index - cfg.long_window_bars
    if start < 0 or index >= len(candles):
        raise ValueError("origin has insufficient or unavailable candle history")
    return TrendDetector(cfg).predict(candles[start:index + 1]).features


def daily_origin_indices(candles: Sequence[Candle], config: TrendConfig | None = None) -> list[int]:
    cfg = config or TrendConfig()
    return [index for index in range(cfg.long_window_bars, len(candles)) if index % 96 == 95]


def future_label(closes: Sequence[float], origin: int, horizon_days: int, cutoff: float = 0.5) -> str:
    bars = horizon_days * 96
    if horizon_days <= 0 or origin + bars >= len(closes):
        raise ValueError("future target window is incomplete")
    returns = [math.log(closes[index] / closes[index - 1]) for index in range(origin + 1, origin + bars + 1)]
    quadratic = math.fsum(value * value for value in returns)
    score = math.fsum(returns) / math.sqrt(quadratic) if quadratic > 0 else 0.0
    return "bull" if score >= cutoff else "bear" if score <= -cutoff else "sideways"


def momentum_label(features: TrendFeatures) -> str:
    value = features.normalized_score_7d
    return "bull" if value >= 0.5 else "bear" if value <= -0.5 else "sideways"


def moving_average_state(features: TrendFeatures) -> str:
    spread = features.ma_spread_normalized
    if spread >= 0.25 and features.return_30d > 0:
        return "bull"
    if spread <= -0.25 and features.return_30d < 0:
        return "bear"
    if abs(spread) <= 0.25 and features.efficiency_30d <= 0.2:
        return "sideways"
    return "transition"


def descriptive_condition(features: TrendFeatures) -> str:
    score, efficiency = features.normalized_score_30d, features.efficiency_30d
    if score >= 0.75 and efficiency >= 0.2:
        return "bull"
    if score <= -0.75 and efficiency >= 0.2:
        return "bear"
    if abs(score) <= 0.25 and efficiency <= 0.2:
        return "range"
    return "mixed"


def _softmax(scores: Sequence[float]) -> list[float]:
    pivot = max(scores)
    values = [math.exp(max(-700.0, min(0.0, score - pivot))) for score in scores]
    total = math.fsum(values)
    return [value / total for value in values]


def fit_multinomial_logistic(
    features: Sequence[Sequence[float]], labels: Sequence[str], *,
    l2: float = 0.1, learning_rate: float = 0.05, max_iterations: int = 2000, tolerance: float = 1e-8,
) -> dict[str, object] | None:
    if len(features) != len(labels) or not features:
        raise ValueError("training features and labels must be nonempty and aligned")
    counts = Counter(labels)
    if any(counts[label] < MIN_TRAIN_CLASS for label in CLASSES):
        return None
    width = len(features[0])
    if width == 0 or any(len(row) != width or not all(math.isfinite(value) for value in row) for row in features):
        raise ValueError("training feature rows must have consistent finite values")
    means = [mean(row[column] for row in features) for column in range(width)]
    scales = [pstdev(row[column] for row in features) for column in range(width)]
    scales = [scale if scale > 1e-12 else 1.0 for scale in scales]
    design = [[1.0] + [(value - means[j]) / scales[j] for j, value in enumerate(row)] for row in features]
    class_index = {label: index for index, label in enumerate(CLASSES)}
    weights = [[0.0] * (width + 1) for _ in CLASSES]
    converged = False
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        gradient = [[0.0] * (width + 1) for _ in CLASSES]
        for row, label in zip(design, labels):
            probabilities = _softmax([math.fsum(w * x for w, x in zip(class_weights, row)) for class_weights in weights])
            actual = class_index[label]
            for class_id, probability in enumerate(probabilities):
                error = probability - (1.0 if class_id == actual else 0.0)
                for column, value in enumerate(row):
                    gradient[class_id][column] += error * value / len(design)
        max_update = 0.0
        for class_id in range(len(CLASSES)):
            for column in range(width + 1):
                if column:
                    gradient[class_id][column] += l2 * weights[class_id][column]
                update = learning_rate * gradient[class_id][column]
                weights[class_id][column] -= update
                max_update = max(max_update, abs(update))
        if max_update < tolerance:
            converged = True
            break
    return {"means": means, "scales": scales, "weights": weights, "converged": converged,
            "iterations": iterations, "class_counts": dict(counts)}


def predict_multinomial(model: dict[str, object], features: Sequence[float]) -> list[float]:
    means, scales, weights = model["means"], model["scales"], model["weights"]
    if len(features) != len(means) or not all(math.isfinite(value) for value in features):
        raise ValueError("prediction features do not match the fitted model")
    row = [1.0] + [(value - means[index]) / scales[index] for index, value in enumerate(features)]
    return _softmax([math.fsum(w * x for w, x in zip(class_weights, row)) for class_weights in weights])


def _argmax(probabilities: Sequence[float]) -> str:
    return CLASSES[max(range(len(CLASSES)), key=lambda index: probabilities[index])]


def classification_metrics(labels: Sequence[str], probabilities: Sequence[Sequence[float]]) -> dict[str, object]:
    if len(labels) != len(probabilities):
        raise ValueError("labels and probabilities are not aligned")
    if not labels:
        return {"n": 0, "accuracy": None, "balanced_accuracy": None, "macro_f1": None,
                "brier": None, "log_loss": None, "ece": None, "class_counts": {label: 0 for label in CLASSES}}
    confusion = {actual: {predicted: 0 for predicted in CLASSES} for actual in CLASSES}
    loss = brier = correct = 0.0
    confidence_rows = []
    for actual, probs in zip(labels, probabilities):
        if len(probs) != len(CLASSES) or any(not math.isfinite(value) or value < 0 for value in probs):
            raise ValueError("invalid probability vector")
        total = math.fsum(probs)
        if abs(total - 1.0) > 1e-8:
            raise ValueError("probability vector must sum to one")
        predicted = _argmax(probs)
        confusion[actual][predicted] += 1
        correct += predicted == actual
        target = [1.0 if actual == label else 0.0 for label in CLASSES]
        brier += math.fsum((probs[index] - target[index]) ** 2 for index in range(len(CLASSES)))
        loss -= math.log(max(probs[CLASSES.index(actual)], 1e-15))
        confidence_rows.append((max(probs), predicted == actual))
    n = len(labels)
    class_counts = {label: sum(confusion[label].values()) for label in CLASSES}
    recalls = [confusion[label][label] / class_counts[label] for label in CLASSES if class_counts[label]]
    f1s = []
    for label in CLASSES:
        tp = confusion[label][label]
        fp = sum(confusion[other][label] for other in CLASSES if other != label)
        fn = class_counts[label] - tp
        f1s.append(2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0)
    ece = 0.0
    for bucket in range(10):
        sample = [(confidence, hit) for confidence, hit in confidence_rows
                  if (bucket / 10 <= confidence < (bucket + 1) / 10) or (bucket == 9 and confidence == 1.0)]
        if sample:
            ece += len(sample) / n * abs(mean(x for x, _ in sample) - mean(float(hit) for _, hit in sample))
    return {"n": n, "accuracy": correct / n, "balanced_accuracy": mean(recalls), "macro_f1": mean(f1s),
            "brier": brier / n, "log_loss": loss / n, "ece": ece, "class_counts": class_counts,
            "confusion": confusion}


def moving_block_delta_ci(
    labels: Sequence[str], left: Sequence[Sequence[float]], right: Sequence[Sequence[float]], *,
    metric: str, block: int = BOOTSTRAP_BLOCK, replicates: int = BOOTSTRAP_REPLICATES, seed: int = BOOTSTRAP_SEED,
) -> tuple[float | None, float | None]:
    if len(labels) < block or len(left) != len(labels) or len(right) != len(labels):
        return None, None
    rng = random.Random(seed)
    estimates = []
    n = len(labels)
    for _ in range(replicates):
        indices = []
        while len(indices) < n:
            start = rng.randrange(n)
            indices.extend((start + offset) % n for offset in range(block))
        indices = indices[:n]
        a = classification_metrics([labels[index] for index in indices], [left[index] for index in indices])[metric]
        b = classification_metrics([labels[index] for index in indices], [right[index] for index in indices])[metric]
        estimates.append(float(a) - float(b))
    estimates.sort()
    return estimates[int(0.025 * (replicates - 1))], estimates[int(0.975 * (replicates - 1))]


def episode_summary(states: Sequence[str]) -> dict[str, object]:
    episodes: list[tuple[str, int]] = []
    for state in states:
        if not episodes or episodes[-1][0] != state:
            episodes.append((state, 1))
        else:
            episodes[-1] = (state, episodes[-1][1] + 1)
    summary = {}
    for state in ("bull", "bear", "sideways", "transition"):
        durations = sorted(duration for label, duration in episodes if label == state)
        summary[state] = {"episodes": len(durations), "median_days": durations[(len(durations) - 1) // 2] if durations else None,
                          "p10_days": durations[int(0.1 * (len(durations) - 1))] if durations else None,
                          "p90_days": durations[int(0.9 * (len(durations) - 1))] if durations else None}
    summary["changes_per_100_origins"] = (100 * sum(left != right for left, right in zip(states, states[1:])) / (len(states) - 1)
                                          if len(states) > 1 else None)
    return summary


def _write_csv(path: Path, rows: Sequence[dict[str, object]], fields: Sequence[str] | None = None) -> None:
    if fields is None:
        fields = tuple(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_research(input_path: Path, output_path: Path) -> dict[str, object]:
    candles, source_hash = load_official_development_candles(input_path)
    if output_path.exists():
        raise FileExistsError(f"refusing to overwrite research output: {output_path}")
    output_path.mkdir(parents=True)
    cfg = TrendConfig()
    split_index = int(0.70 * len(candles))
    indices = daily_origin_indices(candles, cfg)
    closes = [candle.close for candle in candles]
    feature_rows: list[dict[str, object]] = []
    detector = TrendDetector(cfg)
    legacy = RegimeDetector()
    for index in indices:
        window = candles[index - cfg.long_window_bars:index + 1]
        snapshot = detector.predict(window)
        features = snapshot.features
        legacy_history = window[-672:]
        legacy_state = legacy.predict(legacy_history).primary
        legacy_label = {
            RegimeState.UP_TREND: "bull", RegimeState.DOWN_TREND: "bear", RegimeState.RANGE: "sideways",
        }.get(legacy_state, "transition")
        period = "validation" if index >= split_index else "development"
        rv = features.realized_rms_1d
        feature_rows.append({
            "index": index, "as_of": features.as_of.isoformat(), "available_at": features.available_at.isoformat(),
            "period": period, "condition": descriptive_condition(features), "realized_rms_1d": rv,
            "momentum_state": momentum_label(features), "moving_average_state": moving_average_state(features),
            "multi_horizon_state": snapshot.state.value, "legacy_detector_state": legacy_label,
            "trend_strength": snapshot.trend_strength, "persistence": snapshot.persistence,
            "deterioration_score": snapshot.deterioration_score, "uncertainty": snapshot.uncertainty,
            **features.as_dict(),
        })
    development_rv = sorted(float(row["realized_rms_1d"]) for row in feature_rows if row["period"] == "development")
    q10 = development_rv[int(0.10 * (len(development_rv) - 1))]
    q90 = development_rv[int(0.90 * (len(development_rv) - 1))]
    for row in feature_rows:
        value = float(row["realized_rms_1d"])
        row["volatility_condition"] = "low" if value <= q10 else "high" if value >= q90 else "normal"

    _write_csv(output_path / "descriptive_states.csv", feature_rows)
    descriptive_rows = []
    candidates = ("momentum_state", "moving_average_state", "multi_horizon_state", "legacy_detector_state")
    for period in ("development", "validation"):
        selected = [row for row in feature_rows if row["period"] == period]
        for candidate in candidates:
            states = [str(row[candidate]) for row in selected]
            counts = Counter(states)
            episodes = episode_summary(states)
            for state in ("bull", "bear", "sideways", "transition"):
                descriptive_rows.append({
                    "period": period, "candidate": candidate, "state": state,
                    "origins": counts[state], "fraction": counts[state] / len(states) if states else None,
                    "episode_count": episodes[state]["episodes"], "median_duration_days": episodes[state]["median_days"],
                    "p10_duration_days": episodes[state]["p10_days"], "p90_duration_days": episodes[state]["p90_days"],
                    "changes_per_100_origins": episodes["changes_per_100_origins"],
                })
    _write_csv(output_path / "descriptive_diagnostics.csv", descriptive_rows)

    validation_metrics: list[dict[str, object]] = []
    prediction_rows: list[dict[str, object]] = []
    uncertainty_rows: list[dict[str, object]] = []
    condition_metrics: list[dict[str, object]] = []
    yearly_metrics: list[dict[str, object]] = []
    reversal_rows: list[dict[str, object]] = []
    for horizon in HORIZONS_DAYS:
        train = []
        validation = []
        for row in feature_rows:
            index = int(row["index"])
            target_end = index + horizon * 96
            if target_end >= len(candles):
                continue
            label = future_label(closes, index, horizon)
            item = {**row, "future_label": label}
            if index < split_index and target_end < split_index:
                train.append(item)
            elif index >= split_index:
                validation.append(item)
        if not train or not validation:
            raise ValueError(f"no train/validation samples for {horizon}d target")
        train_x = [[float(item[name]) for name in FEATURE_NAMES] for item in train]
        train_y = [str(item["future_label"]) for item in train]
        counts = Counter(train_y)
        base_probs = [counts[label] / len(train_y) for label in CLASSES]
        model = fit_multinomial_logistic(train_x, train_y)
        model_status = "fitted_and_converged" if model and model["converged"] else "unavailable_insufficient_class_support" if model is None else "unavailable_not_converged"
        probabilities_by_model: dict[str, list[list[float]]] = {
            "base_rate": [base_probs[:] for _ in validation],
            "trailing_momentum": [],
        }
        for item in validation:
            predicted = CLASSES.index(momentum_label(TrendFeatures(**{
                "as_of": datetime.fromisoformat(str(item["as_of"])),
                "available_at": datetime.fromisoformat(str(item["available_at"])),
                **{name: float(item[name]) for name in FEATURE_NAMES},
            })))
            one_hot = [1e-6] * len(CLASSES)
            one_hot[predicted] = 1.0 - 2e-6
            probabilities_by_model["trailing_momentum"].append(one_hot)
        if model and model["converged"]:
            probabilities_by_model["multinomial_logistic"] = [
                predict_multinomial(model, [float(item[name]) for name in FEATURE_NAMES]) for item in validation
            ]
        labels = [str(item["future_label"]) for item in validation]
        predictions_by_name = {name: [_argmax(probs) for probs in probability_rows]
                               for name, probability_rows in probabilities_by_model.items()}
        for model_name, probability_rows in probabilities_by_model.items():
            metrics = classification_metrics(labels, probability_rows)
            if model_name == "trailing_momentum":
                # This is an uncalibrated hard-label baseline. Do not present
                # the numerical one-hot encoding used for argmax as probabilities.
                metrics.update({"brier": None, "log_loss": None, "ece": None})
            validation_metrics.append({"horizon_days": horizon, "model": model_name, **metrics,
                                       "train_n": len(train), "train_class_counts": json.dumps(dict(counts), sort_keys=True),
                                       "model_status": model_status if model_name == "multinomial_logistic" else "available"})
            for item, probabilities, predicted in zip(validation, probability_rows, predictions_by_name[model_name]):
                prediction_rows.append({
                    "as_of": item["as_of"], "available_at": item["available_at"], "horizon_days": horizon,
                    "target_end_index": int(item["index"]) + horizon * 96, "future_label": item["future_label"],
                    "condition": item["condition"], "volatility_condition": item["volatility_condition"],
                    "year": str(item["as_of"])[:4], "model": model_name, "predicted_label": predicted,
                    **{f"p_{label}": probabilities[index] for index, label in enumerate(CLASSES)},
                })
            for stratification, group_names in (
                ("condition", ("bull", "bear", "range", "mixed")),
                ("volatility_condition", ("low", "normal", "high")),
            ):
                for group in group_names:
                    subset = [index for index, item in enumerate(validation) if item[stratification] == group]
                    subset_metrics = classification_metrics([labels[index] for index in subset],
                                                            [probability_rows[index] for index in subset])
                    condition_metrics.append({"horizon_days": horizon, "model": model_name,
                                              "stratification": stratification, "group": group,
                                              **subset_metrics})
            years = sorted({str(item["as_of"])[:4] for item in validation})
            for year in years:
                subset = [index for index, item in enumerate(validation) if str(item["as_of"])[:4] == year]
                subset_metrics = classification_metrics([labels[index] for index in subset],
                                                        [probability_rows[index] for index in subset])
                yearly_metrics.append({"horizon_days": horizon, "model": model_name, "year": year, **subset_metrics})
        for baseline, metrics_to_compare in (("base_rate", ("brier", "macro_f1", "balanced_accuracy")),
                                             ("trailing_momentum", ("macro_f1", "balanced_accuracy"))):
            if "multinomial_logistic" not in probabilities_by_model:
                for metric in metrics_to_compare:
                    uncertainty_rows.append({"horizon_days": horizon, "candidate": "multinomial_logistic",
                                             "baseline": baseline, "metric": f"{metric}_delta_candidate_minus_baseline",
                                             "n": len(validation), "ci_low": None, "ci_high": None,
                                             "status": model_status, "block_origins": BOOTSTRAP_BLOCK,
                                             "replicates": BOOTSTRAP_REPLICATES})
                continue
            for metric in metrics_to_compare:
                low, high = moving_block_delta_ci(labels, probabilities_by_model["multinomial_logistic"],
                                                  probabilities_by_model[baseline], metric=metric)
                uncertainty_rows.append({"horizon_days": horizon, "candidate": "multinomial_logistic",
                                         "baseline": baseline, "metric": f"{metric}_delta_candidate_minus_baseline",
                                         "n": len(validation), "ci_low": low, "ci_high": high,
                                         "status": "estimated" if low is not None else "insufficient_samples",
                                         "block_origins": BOOTSTRAP_BLOCK, "replicates": BOOTSTRAP_REPLICATES})
        for item in validation:
            state = str(item["multi_horizon_state"])
            future = str(item["future_label"])
            if state not in ("bull", "bear") or future == "sideways":
                continue
            event = int(future != state)
            reversal_rows.append({"horizon_days": horizon, "score": item["deterioration_score"],
                                  "reversal": event, "as_of": item["as_of"]})

    _write_csv(output_path / "prediction_metrics.csv", validation_metrics)
    _write_csv(output_path / "predictions.csv", prediction_rows)
    _write_csv(output_path / "condition_metrics.csv", condition_metrics)
    _write_csv(output_path / "yearly_metrics.csv", yearly_metrics)
    _write_csv(output_path / "uncertainty.csv", uncertainty_rows)
    reversal_metrics = []
    for horizon in HORIZONS_DAYS:
        sample = [item for item in reversal_rows if item["horizon_days"] == horizon]
        positive = [float(item["score"]) for item in sample if item["reversal"]]
        negative = [float(item["score"]) for item in sample if not item["reversal"]]
        auc = (sum((p > n) + 0.5 * (p == n) for p in positive for n in negative) / (len(positive) * len(negative))
               if len(positive) >= 100 and len(negative) >= 100 else None)
        reversal_metrics.append({"horizon_days": horizon, "n": len(sample), "reversals": len(positive),
                                 "non_reversals": len(negative), "deterioration_score_auc": auc,
                                 "status": "estimated" if auc is not None else "insufficient_class_support"})
    _write_csv(output_path / "deterioration_metrics.csv", reversal_metrics)

    sensitivity_rows = []
    for scale in (0.8, 1.0, 1.2):
        scaled = replace(cfg, bull_score_min=cfg.bull_score_min * scale,
                         bear_score_max=cfg.bear_score_max * scale, long_score_min=cfg.long_score_min * scale,
                         side_short_score_max=cfg.side_short_score_max * scale,
                         side_long_score_max=cfg.side_long_score_max * scale,
                         directional_efficiency_min=min(1.0, cfg.directional_efficiency_min * scale),
                         side_efficiency_max=min(1.0, cfg.side_efficiency_max * scale),
                         directional_persistence_min=min(1.0, cfg.directional_persistence_min * scale))
        scaled_detector = TrendDetector(scaled)
        for period in ("development", "validation"):
            selected = [row for row in feature_rows if row["period"] == period]
            states = [scaled_detector.predict(candles[int(row["index"]) - cfg.long_window_bars:int(row["index"]) + 1]).state.value
                      for row in selected]
            counts = Counter(states)
            summary = episode_summary(states)
            sensitivity_rows.append({"threshold_scale": scale, "period": period,
                                     "origins": len(states), **{f"count_{state}": counts[state] for state in
                                     ("bull", "bear", "sideways", "transition")},
                                     "changes_per_100_origins": summary["changes_per_100_origins"]})
    _write_csv(output_path / "threshold_sensitivity.csv", sensitivity_rows)

    config = {
        "sampling": "once daily at 23:45 UTC candle-open label; features available at 00:00 UTC next day",
        "split_fraction": 0.70, "split_index": split_index, "feature_windows_bars": {"1d": 96, "7d": 672, "30d": 2880},
        "target_horizons_days": list(HORIZONS_DAYS), "future_label": "sum(log returns)/sqrt(sum(squared log returns)); cutoffs +/-0.5",
        "logistic": {"l2": 0.1, "learning_rate": 0.05, "max_iterations": 2000, "tolerance": 1e-8,
                     "minimum_train_per_class": MIN_TRAIN_CLASS},
        "bootstrap": {"method": "paired circular moving blocks", "block_origins": BOOTSTRAP_BLOCK,
                      "replicates": BOOTSTRAP_REPLICATES, "seed": BOOTSTRAP_SEED},
        "development_volatility_q10": q10, "development_volatility_q90": q90,
        "descriptive_sensitivity_multipliers": [0.8, 1.0, 1.2],
        "no_tuning_on_validation": True,
    }
    outputs = {}
    for path in sorted(item for item in output_path.iterdir() if item.is_file()):
        outputs[path.name] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    code_hashes = {
        "trend_component_sha256": sha256_file(Path(__file__).parents[1] / "crypto_bot" / "intelligence" / "trend.py"),
        "research_pipeline_sha256": sha256_file(Path(__file__)),
    }
    manifest = {
        "schema_version": "athena.btc_trend_research.v1", "source": str(input_path),
        "source_sha256": source_hash, "row_count": len(candles),
        "first_open_utc": candles[0].timestamp.isoformat(), "last_open_utc": candles[-1].timestamp.isoformat(),
        "last_available_at_utc": (candles[-1].timestamp + timedelta(minutes=15)).isoformat(),
        "split_index": split_index, "split_timestamp_utc": candles[split_index].timestamp.isoformat(),
        "origin_count": len(feature_rows), "development_origins": sum(row["period"] == "development" for row in feature_rows),
        "validation_origins": sum(row["period"] == "validation" for row in feature_rows),
        "feature_names": list(FEATURE_NAMES), "configuration": config, "code_hashes": code_hashes,
        "outputs": outputs,
        "data_boundary": {"maximum_permitted_open_utc": MAX_SOURCE_OPEN_UTC.isoformat(),
                          "reserved_extension_accessed": False, "frozen_inputs_modified": False},
        "interpretation": "Descriptive states are operational partitions, not ground truth. Future labels are operational targets, not objective market regimes. No trading evaluation.",
    }
    with (output_path / "manifest.json").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n")
    metric_index = {(int(row["horizon_days"]), str(row["model"])): row for row in validation_metrics}
    first_validation_origin = next(row for row in feature_rows if row["period"] == "validation")
    validation_state_rows = [row for row in descriptive_rows
                             if row["period"] == "validation" and row["candidate"] == "multi_horizon_state"]
    validation_transition = next(row for row in validation_state_rows if row["state"] == "transition")
    logistic_sideways = {horizon: sum(row["horizon_days"] == horizon and row["model"] == "multinomial_logistic"
                                     and row["predicted_label"] == "sideways" for row in prediction_rows)
                        for horizon in HORIZONS_DAYS}
    sensitivity_at_one = next(row for row in sensitivity_rows
                              if row["period"] == "validation" and float(row["threshold_scale"]) == 1.0)
    report_lines = [
        "# BTC Trend Intelligence Research and Calibration",
        "",
        "## Scope and reproducibility",
        "",
        f"Source: 233,760 official Binance USD-M BTCUSDT 15m candles, SHA-256 `{source_hash}`, ending 2026-08-31 23:45 UTC. No September 2026 onward data was accessed. The source remains separate and unchanged. The 70/30 chronological candle split uses row index `{split_index}` at `{manifest['split_timestamp_utc']}`. There are {manifest['development_origins']} development and {manifest['validation_origins']} validation daily origins; first validation origin is `{first_validation_origin['as_of']}` and its features are available at `{first_validation_origin['available_at']}`. Development examples whose targets touch validation were purged.",
        "",
        "The report tables are generated from the adjacent CSV artifacts; `manifest.json` hashes every output and records the exact source, configuration, and code hashes.",
        "",
        "## Prediction results",
        "",
        "Targets are future bull/bear/sideways operational labels from horizon return divided by future quadratic variation (cutoffs +/-0.5). These labels are not objective ground truth. At an origin, features use completed candles through 23:45 UTC and become available at midnight; target returns begin after that close. The validation metrics below are classification scores, not trading results. The trailing-momentum comparator is a hard-label baseline; its Brier, log loss, and ECE are unavailable because no development-fitted probability calibration was specified.",
        "",
        "| Horizon | Model | n | Accuracy | Balanced accuracy | Macro-F1 | Brier | Log loss | ECE |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    fmt = lambda value, digits: "n/a" if value is None else format(float(value), f".{digits}f")
    for horizon in HORIZONS_DAYS:
        for model_name in ("base_rate", "trailing_momentum", "multinomial_logistic"):
            row = metric_index.get((horizon, model_name))
            if row:
                report_lines.append(f"| {horizon}d | {model_name} | {row['n']} | {fmt(row['accuracy'], 3)} | {fmt(row['balanced_accuracy'], 3)} | {fmt(row['macro_f1'], 3)} | {fmt(row['brier'], 4)} | {fmt(row['log_loss'], 4)} | {fmt(row['ece'], 3)} |")
            else:
                report_lines.append(f"| {horizon}d | {model_name} | 0 | n/a | n/a | n/a | n/a | n/a | n/a |")
    report_lines.extend(["", "## Descriptive candidates", "",
                         "Current detector validation state counts: " + ", ".join(
                             f"{row['state']}={row['origins']} ({float(row['fraction']):.1%})"
                             for row in validation_state_rows) + f". At the frozen thresholds, transition is {float(validation_transition['fraction']):.1%}; there are no bull or bear outputs. Its deterioration/reversal sample is therefore empty at all three horizons.", "",
                         f"Threshold sensitivity (validation, {int(sensitivity_at_one['origins'])} origins): scale 0.8 gives bull/bear/sideways/transition = {sensitivity_rows[1]['count_bull']}/{sensitivity_rows[1]['count_bear']}/{sensitivity_rows[1]['count_sideways']}/{sensitivity_rows[1]['count_transition']}; scale 1.0 gives {sensitivity_at_one['count_bull']}/{sensitivity_at_one['count_bear']}/{sensitivity_at_one['count_sideways']}/{sensitivity_at_one['count_transition']}; scale 1.2 gives {sensitivity_rows[5]['count_bull']}/{sensitivity_rows[5]['count_bear']}/{sensitivity_rows[5]['count_sideways']}/{sensitivity_rows[5]['count_transition']}. These are sensitivity diagnostics, not grounds for recalibration. Full state durations and candidate frequencies are in `descriptive_diagnostics.csv`; all daily outputs are in `descriptive_states.csv`.", "",
                         "`condition_metrics.csv` stratifies forecasts by a separate trailing 30-day descriptive label (normalized return plus efficiency), and by development-fitted 1-day realized-volatility cutoffs. The labels are available at the forecast origin and are not Athena detector outputs, future labels, or ground truth. Empty bull/bear condition groups are explicit with n=0 and unavailable metrics. High-volatility validation counts are small and should not be interpreted as reliable subgroup evidence. Yearly results and subgroup counts are in `yearly_metrics.csv` and `condition_metrics.csv`.", "",
                         "## Interpretation", "",
                         "The existing multi-horizon rule detector does not establish useful trend description in this sample: it emits no bull/bear validation states and about nine-tenths transition. Its rule-state frequencies, persistence, and transitions are diagnostics only; there are no objective contemporaneous trend labels to score. The moving-average descriptive rule provides broader states, but these operational partitions are also not ground truth.", "",
                         "For predictive labels, comparisons are mixed rather than a consistent win. Versus the base-rate baseline, logistic macro-F1 improves at 3d and 7d, but its Brier differences are near zero and all paired 14-origin block-bootstrap intervals include zero: " + "; ".join(
                             f"{h}d [{next(row['ci_low'] for row in uncertainty_rows if int(row['horizon_days']) == h and row['baseline'] == 'base_rate' and row['metric'] == 'brier_delta_candidate_minus_baseline'):.4f}, {next(row['ci_high'] for row in uncertainty_rows if int(row['horizon_days']) == h and row['baseline'] == 'base_rate' and row['metric'] == 'brier_delta_candidate_minus_baseline'):.4f}]"
                             for h in HORIZONS_DAYS) + f". But logistic accuracy is not better than base rate at any horizon, and its balanced accuracy is unchanged at 1d then lower at 3d and 7d. Logistic vs base-rate macro-F1 block-bootstrap intervals are positive at 3d and 7d, so this narrower improvement is reported rather than dismissed. Versus trailing momentum, logistic macro-F1 is lower at all horizons; paired balanced-accuracy intervals include zero. Logistic predicts sideways for {logistic_sideways[1]}/{next(row['n'] for row in validation_metrics if row['horizon_days'] == 1 and row['model'] == 'multinomial_logistic')}, {logistic_sideways[3]}/{next(row['n'] for row in validation_metrics if row['horizon_days'] == 3 and row['model'] == 'multinomial_logistic')}, and {logistic_sideways[7]}/{next(row['n'] for row in validation_metrics if row['horizon_days'] == 7 and row['model'] == 'multinomial_logistic')} predictions at 1d/3d/7d. The momentum comparator is hard-label only; no probability-score comparison is valid. These are one chronological split results, with overlapping targets and approximate 14-origin/500-replicate circular moving-block bootstrap intervals; high-volatility condition samples are too small for strong conclusions. No universal trend ground truth exists, and all operational labels depend on declared choices.", "",
                         "## Readiness decision", "",
                         "**Not ready.** The current component fails descriptive coverage (zero directional validation states, approximately 89% transition at frozen thresholds). The logistic model shows a limited macro-F1 improvement over base rate at 3d/7d, but not accuracy, balanced accuracy, or Brier; versus the trailing-momentum comparator its macro-F1 is worse at every horizon and balanced-accuracy comparisons are inconclusive. It therefore fails the predeclared requirement for consistent improvement over both transparent baselines. The alternative descriptive rules remain research candidates only. Threshold balancing is not justified by these data. Further work should first define external, independently adjudicated trend-event references or test whether the existing operational labels answer a decision-relevant research question, then validate across an authorized independent period. This is not a trading-performance conclusion.", "",
                         "## Reproduction", "",
                         'From the repository root, run: `python -m tools.run_btc_trend_research --input "G:\\Athena\'s Datasets\\binance_usdm_btcusdt_20261213\\normalized\\candles_15m.csv" --output reports/btc_trend_research_20261222`. The runner rejects any source whose hash, row count, or last candle differs from the frozen development file, rejects non-contiguous/invalid candles, and refuses to overwrite an existing output package. `manifest.json` records config, source and code hashes, output SHA-256 hashes, split, and the explicit reserved-data boundary.', "",
                         "No classification or predictive score is evidence of profitability. The component has no strategy-selection, simulator, or execution authority.", ""])
    with (output_path / "research_report.md").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(report_lines))
    manifest["outputs"]["research_report.md"] = {"sha256": sha256_file(output_path / "research_report.md"),
                                                   "bytes": (output_path / "research_report.md").stat().st_size}
    with (output_path / "manifest.json").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = run_research(args.input, args.output)
    print(json.dumps({"output": str(args.output.resolve()), "source_sha256": manifest["source_sha256"],
                      "origins": manifest["origin_count"], "validation_origins": manifest["validation_origins"],
                      "outputs": len(manifest["outputs"]), "reserved_extension_accessed": False}, indent=2))


if __name__ == "__main__":
    main()
