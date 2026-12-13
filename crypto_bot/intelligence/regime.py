from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import exp, log
from typing import Sequence

from ..models import Candle
from ._validation import availability_time, validate_candles


class RegimeState(str, Enum):
    UP_TREND = "up_trend"
    DOWN_TREND = "down_trend"
    RANGE = "range"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"
    TRANSITION = "transition"


@dataclass(frozen=True, slots=True)
class RegimeOutput:
    as_of: object
    available_at: object
    probabilities: dict[RegimeState, float]
    primary: RegimeState
    uncertainty: float
    persistence: float
    trend_efficiency: float


@dataclass(frozen=True, slots=True)
class RegimeConfig:
    interval_minutes: int = 15
    lookback: int = 96
    trend_threshold: float = 0.45
    high_volatility_threshold: float = 0.04
    low_volatility_threshold: float = 0.008
    confidence_threshold: float = 0.45


class RegimeDetector:
    """Causal, untrained baseline; thresholds require later walk-forward calibration."""

    def __init__(self, config: RegimeConfig | None = None) -> None:
        self.config = config or RegimeConfig()

    def predict(self, candles: Sequence[Candle]) -> RegimeOutput:
        validate_candles(candles, self.config.interval_minutes)
        tail = candles[-self.config.lookback:]
        if len(tail) < 3:
            raise ValueError("insufficient history for regime features")
        returns = [b.close / a.close - 1 for a, b in zip(tail, tail[1:])]
        vol = (sum(r*r for r in returns) / len(returns)) ** 0.5
        efficiency = abs(tail[-1].close / tail[0].close - 1) / max(sum(abs(r) for r in returns), 1e-15)
        direction = 1 if tail[-1].close >= tail[0].close else -1
        raw = {
            RegimeState.UP_TREND: max(0.0, direction * efficiency - self.config.trend_threshold) * 8 if direction > 0 else 0.0,
            RegimeState.DOWN_TREND: max(0.0, direction * efficiency - self.config.trend_threshold) * 8 if direction < 0 else 0.0,
            RegimeState.RANGE: max(0.0, self.config.trend_threshold - efficiency) * 4,
            RegimeState.HIGH_VOLATILITY: max(0.0, vol / self.config.high_volatility_threshold - 1) * 3,
            RegimeState.LOW_VOLATILITY: max(0.0, self.config.low_volatility_threshold / max(vol, 1e-15) - 1) * 3,
        }
        # Include a neutral prior so the output is defined when no threshold fires.
        weights = {state: exp(min(score, 20)) for state, score in raw.items()}
        weights[RegimeState.TRANSITION] = 1.0
        total = sum(weights.values())
        probs = {state: value / total for state, value in weights.items()}
        best = max(probs, key=probs.get)
        primary = best if probs[best] >= self.config.confidence_threshold else RegimeState.TRANSITION
        uncertainty = -sum(p * log(p) for p in probs.values() if p > 0)
        persistence = sum((r >= 0) == (direction > 0) for r in returns) / len(returns)
        return RegimeOutput(tail[-1].timestamp, availability_time(tail[-1], self.config.interval_minutes), probs, primary, uncertainty, persistence, efficiency)
