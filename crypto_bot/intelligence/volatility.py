from __future__ import annotations

from dataclasses import dataclass
from math import log, sqrt
from typing import Sequence

from ..models import Candle
from ._validation import availability_time, validate_candles


@dataclass(frozen=True, slots=True)
class VolatilityForecast:
    as_of: object
    available_at: object
    interval_minutes: int
    current_realized_volatility: float
    horizon_stddev: dict[int, float]
    ewma_bar_variance: float


@dataclass(frozen=True, slots=True)
class VolatilityConfig:
    interval_minutes: int = 15
    lookback: int = 672
    ewma_lambda: float = 0.94


class VolatilityEstimator:
    """EWMA variance baseline; horizon outputs are forecast return standard deviations."""

    def __init__(self, config: VolatilityConfig | None = None) -> None:
        self.config = config or VolatilityConfig()

    def predict(self, candles: Sequence[Candle], horizons_minutes: Sequence[int] = (60, 240, 1440, 10080)) -> VolatilityForecast:
        validate_candles(candles, self.config.interval_minutes)
        if not 0 < self.config.ewma_lambda < 1:
            raise ValueError("ewma_lambda must be in (0, 1)")
        tail = candles[-(self.config.lookback + 1):]
        returns = [log(b.close / a.close) for a, b in zip(tail, tail[1:])]
        if len(returns) < 2:
            raise ValueError("insufficient history for volatility estimate")
        variance = sum(r*r for r in returns[:2]) / 2
        lam = self.config.ewma_lambda
        for ret in returns[2:]:
            variance = lam * variance + (1 - lam) * ret * ret
        forecasts = {}
        for horizon in horizons_minutes:
            if horizon <= 0 or horizon % self.config.interval_minutes:
                raise ValueError("horizons must be positive multiples of interval_minutes")
            forecasts[horizon] = sqrt(variance * (horizon / self.config.interval_minutes))
        rv = sqrt(sum(r*r for r in returns) / len(returns))
        return VolatilityForecast(tail[-1].timestamp, availability_time(tail[-1], self.config.interval_minutes), self.config.interval_minutes, rv, forecasts, variance)
