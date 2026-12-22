from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from math import fsum, isfinite, log, sqrt
from statistics import mean
from typing import Sequence

from ..models import Candle
from ._validation import availability_time, validate_candles


class TrendState(str, Enum):
    BULL = "bull"
    BEAR = "bear"
    SIDEWAYS = "sideways"
    TRANSITION = "transition"


@dataclass(frozen=True, slots=True)
class TrendConfig:
    interval_minutes: int = 15
    short_window_bars: int = 672
    long_window_bars: int = 2880
    bull_score_min: float = 0.5
    bear_score_max: float = -0.5
    long_score_min: float = 0.25
    side_short_score_max: float = 0.25
    side_long_score_max: float = 0.5
    directional_efficiency_min: float = 0.2
    side_efficiency_max: float = 0.2
    directional_persistence_min: float = 0.55


@dataclass(frozen=True, slots=True)
class TrendFeatures:
    as_of: datetime
    available_at: datetime
    return_1d: float
    return_7d: float
    return_30d: float
    realized_rms_1d: float
    realized_rms_7d: float
    realized_rms_30d: float
    efficiency_7d: float
    efficiency_30d: float
    normalized_score_7d: float
    normalized_score_30d: float
    ma_spread_normalized: float
    persistence_7d: float
    persistence_30d: float

    def as_dict(self) -> dict[str, float]:
        return {
            "return_1d": self.return_1d,
            "return_7d": self.return_7d,
            "return_30d": self.return_30d,
            "realized_rms_1d": self.realized_rms_1d,
            "realized_rms_7d": self.realized_rms_7d,
            "realized_rms_30d": self.realized_rms_30d,
            "efficiency_7d": self.efficiency_7d,
            "efficiency_30d": self.efficiency_30d,
            "normalized_score_7d": self.normalized_score_7d,
            "normalized_score_30d": self.normalized_score_30d,
            "ma_spread_normalized": self.ma_spread_normalized,
            "persistence_7d": self.persistence_7d,
            "persistence_30d": self.persistence_30d,
        }


@dataclass(frozen=True, slots=True)
class TrendSnapshot:
    as_of: datetime
    available_at: datetime
    state: TrendState
    trend_strength: float
    persistence: float
    deterioration_score: float | None
    uncertainty: float
    features: TrendFeatures
    uncertainty_semantics: str = "heuristic rule ambiguity; not a calibrated probability"


def _bounded(value: float) -> float:
    return min(1.0, max(0.0, value))


def _returns(closes: Sequence[float]) -> list[float]:
    return [log(right / left) for left, right in zip(closes, closes[1:])]


def _window_metrics(returns: Sequence[float]) -> tuple[float, float, float, float, float]:
    total = fsum(returns)
    quadratic = fsum(value * value for value in returns)
    rms = sqrt(quadratic / len(returns)) if returns else 0.0
    efficiency = abs(total) / max(fsum(abs(value) for value in returns), 1e-15)
    score = total / sqrt(quadratic) if quadratic > 0 else 0.0
    direction = 1 if total > 0 else -1 if total < 0 else 0
    persistence = (sum(value * direction > 0 for value in returns) / len(returns)
                   if direction else 0.5)
    return total, rms, efficiency, score, persistence


def calculate_trend_features(candles: Sequence[Candle], config: TrendConfig | None = None) -> TrendFeatures:
    """Build trailing features at the latest completed candle; never reads future bars."""
    cfg = config or TrendConfig()
    if cfg.interval_minutes != 15:
        raise ValueError("BTC trend intelligence requires 15-minute candles")
    if cfg.short_window_bars < 3 or cfg.long_window_bars <= cfg.short_window_bars:
        raise ValueError("trend windows must satisfy 3 <= short_window_bars < long_window_bars")
    validate_candles(candles, cfg.interval_minutes)
    if len(candles) < cfg.long_window_bars + 1:
        raise ValueError(f"insufficient history: need {cfg.long_window_bars + 1} candles")
    tail = candles[-(cfg.long_window_bars + 1):]
    closes = [candle.close for candle in tail]
    all_returns = _returns(closes)
    short_returns = all_returns[-cfg.short_window_bars:]
    day_bars = max(2, round(1440 / cfg.interval_minutes))
    day_returns = all_returns[-day_bars:]
    ret_1d, rms_1d, _, _, _ = _window_metrics(day_returns)
    ret_7d, rms_7d, eff_7d, score_7d, persist_7d = _window_metrics(short_returns)
    ret_30d, rms_30d, eff_30d, score_30d, persist_30d = _window_metrics(all_returns)
    short_mean = mean(log(value) for value in closes[-cfg.short_window_bars:])
    long_mean = mean(log(value) for value in closes[-cfg.long_window_bars:])
    ma_spread = (short_mean - long_mean) / max(sqrt(fsum(value * value for value in all_returns)), 1e-15)
    values = (ret_1d, ret_7d, ret_30d, rms_1d, rms_7d, rms_30d, eff_7d, eff_30d,
              score_7d, score_30d, ma_spread, persist_7d, persist_30d)
    if not all(isfinite(value) for value in values):
        raise ValueError("trend feature calculation produced a non-finite value")
    last = tail[-1]
    return TrendFeatures(
        as_of=last.timestamp,
        available_at=availability_time(last, cfg.interval_minutes),
        return_1d=ret_1d,
        return_7d=ret_7d,
        return_30d=ret_30d,
        realized_rms_1d=rms_1d,
        realized_rms_7d=rms_7d,
        realized_rms_30d=rms_30d,
        efficiency_7d=eff_7d,
        efficiency_30d=eff_30d,
        normalized_score_7d=score_7d,
        normalized_score_30d=score_30d,
        ma_spread_normalized=ma_spread,
        persistence_7d=persist_7d,
        persistence_30d=persist_30d,
    )


class TrendDetector:
    """Interpretable point-in-time trend description, with no trading authority."""

    def __init__(self, config: TrendConfig | None = None) -> None:
        self.config = config or TrendConfig()
        cfg = self.config
        if cfg.interval_minutes != 15 or cfg.short_window_bars < 3 or cfg.long_window_bars <= cfg.short_window_bars:
            raise ValueError("invalid trend window configuration")
        if not all(isfinite(value) for value in (
            cfg.bull_score_min, cfg.bear_score_max, cfg.long_score_min, cfg.side_short_score_max,
            cfg.side_long_score_max, cfg.directional_efficiency_min, cfg.side_efficiency_max,
            cfg.directional_persistence_min,
        )):
            raise ValueError("trend thresholds must be finite")
        if cfg.bull_score_min <= 0 or cfg.bear_score_max >= 0 or cfg.long_score_min < 0:
            raise ValueError("trend score thresholds must have valid signs")
        if any(not 0 <= value <= 1 for value in (
            cfg.side_short_score_max, cfg.side_long_score_max, cfg.directional_efficiency_min,
            cfg.side_efficiency_max, cfg.directional_persistence_min,
        )):
            raise ValueError("efficiency, persistence, and sideways thresholds must be in [0, 1]")

    def predict(self, candles: Sequence[Candle]) -> TrendSnapshot:
        features = calculate_trend_features(candles, self.config)
        cfg = self.config
        short = features.normalized_score_7d
        long = features.normalized_score_30d
        direction_strength = _bounded(abs(short) / 3.0)
        agreement = 1.0 if short * long > 0 else 0.0
        trend_strength = _bounded(
            0.40 * direction_strength + 0.30 * features.efficiency_7d + 0.30 * features.persistence_7d
        ) * (0.7 + 0.3 * agreement)
        bull = (short >= cfg.bull_score_min and long >= cfg.long_score_min
                and features.efficiency_7d >= cfg.directional_efficiency_min
                and features.persistence_7d >= cfg.directional_persistence_min)
        bear = (short <= cfg.bear_score_max and long <= -cfg.long_score_min
                and features.efficiency_7d >= cfg.directional_efficiency_min
                and features.persistence_7d >= cfg.directional_persistence_min)
        sideways = (abs(short) <= cfg.side_short_score_max and abs(long) <= cfg.side_long_score_max
                    and features.efficiency_30d <= cfg.side_efficiency_max)
        state = TrendState.BULL if bull else TrendState.BEAR if bear else TrendState.SIDEWAYS if sideways else TrendState.TRANSITION
        evidence = 0.0
        if state in (TrendState.BULL, TrendState.BEAR):
            evidence = (min(1.0, abs(short) / max(cfg.bull_score_min, abs(cfg.bear_score_max)))
                        * min(1.0, features.persistence_7d / max(cfg.directional_persistence_min, 1e-12)))
        elif state is TrendState.SIDEWAYS:
            evidence = min(1.0, (1.0 - abs(short) / max(cfg.side_short_score_max, 1e-12))
                           * (1.0 - features.efficiency_30d / max(cfg.side_efficiency_max, 1e-12)))
        uncertainty = _bounded(1.0 - evidence)
        deterioration = None
        if state in (TrendState.BULL, TrendState.BEAR):
            disagreement = 0.0 if short * long > 0 else 1.0
            deterioration = _bounded(
                0.50 * (1.0 - features.persistence_7d)
                + 0.30 * disagreement
                + 0.20 * (1.0 - direction_strength)
            )
        return TrendSnapshot(
            as_of=features.as_of,
            available_at=features.available_at,
            state=state,
            trend_strength=trend_strength,
            persistence=features.persistence_7d,
            deterioration_score=deterioration,
            uncertainty=uncertainty,
            features=features,
        )
