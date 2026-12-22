"""Causal, interpretable BTC momentum measurements with no execution authority."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import fsum, isfinite, log, sqrt
from typing import Sequence

from ..models import Candle
from ._validation import availability_time, validate_candles


DEFAULT_WINDOWS_BARS = (96, 288, 672, 1344, 2880)


@dataclass(frozen=True, slots=True)
class MomentumConfig:
    interval_minutes: int = 15
    windows_bars: tuple[int, ...] = DEFAULT_WINDOWS_BARS
    acceleration_short_bars: int = 96
    acceleration_long_bars: int = 672
    agreement_reference_bars: int = 672
    agreement_windows_bars: tuple[int, ...] = (96, 288, 672, 2880)


@dataclass(frozen=True, slots=True)
class MomentumMeasurement:
    lookback_bars: int
    cumulative_log_return: float
    return_per_day: float
    quadratic_variation: float
    realized_rms_per_bar: float
    normalized_momentum: float
    directional_efficiency: float
    directional_persistence: float


@dataclass(frozen=True, slots=True)
class MomentumSnapshot:
    as_of: datetime
    available_at: datetime
    interval_minutes: int
    measurements: tuple[MomentumMeasurement, ...]
    acceleration: float
    multi_timeframe_agreement: float

    def by_lookback(self) -> dict[int, MomentumMeasurement]:
        return {item.lookback_bars: item for item in self.measurements}

    def as_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "as_of": self.as_of.isoformat(),
            "available_at": self.available_at.isoformat(),
            "acceleration": self.acceleration,
            "multi_timeframe_agreement": self.multi_timeframe_agreement,
        }
        for item in self.measurements:
            prefix = f"lookback_{item.lookback_bars}bars"
            result.update({
                f"{prefix}_cumulative_log_return": item.cumulative_log_return,
                f"{prefix}_return_per_day": item.return_per_day,
                f"{prefix}_quadratic_variation": item.quadratic_variation,
                f"{prefix}_realized_rms_per_bar": item.realized_rms_per_bar,
                f"{prefix}_normalized_momentum": item.normalized_momentum,
                f"{prefix}_directional_efficiency": item.directional_efficiency,
                f"{prefix}_directional_persistence": item.directional_persistence,
            })
        return result


class MomentumEstimator:
    """Return causal multi-window momentum and persistence measurements."""

    def __init__(self, config: MomentumConfig | None = None) -> None:
        self.config = config or MomentumConfig()
        cfg = self.config
        if cfg.interval_minutes != 15:
            raise ValueError("BTC momentum estimator requires 15-minute candles")
        windows = cfg.windows_bars
        if (not windows or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in windows)
                or tuple(sorted(set(windows))) != windows):
            raise ValueError("momentum windows must be unique, positive, and increasing")
        if cfg.acceleration_short_bars not in windows or cfg.acceleration_long_bars not in windows:
            raise ValueError("acceleration windows must be present in windows_bars")
        if cfg.agreement_reference_bars not in windows:
            raise ValueError("agreement reference must be present in windows_bars")
        if cfg.acceleration_short_bars >= cfg.acceleration_long_bars:
            raise ValueError("acceleration short window must be smaller than long window")
        if (not cfg.agreement_windows_bars
                or any(value not in windows for value in cfg.agreement_windows_bars)):
            raise ValueError("agreement windows must be a nonempty subset of windows_bars")

    def measure(self, candles: Sequence[Candle]) -> MomentumSnapshot:
        cfg = self.config
        validate_candles(candles, cfg.interval_minutes)
        max_window = cfg.windows_bars[-1]
        if len(candles) < max_window + 1:
            raise ValueError(f"insufficient history: need {max_window + 1} candles")
        tail = candles[-(max_window + 1):]
        closes = [item.close for item in tail]
        returns = [log(right / left) for left, right in zip(closes, closes[1:])]
        measurements: list[MomentumMeasurement] = []
        for window in cfg.windows_bars:
            selected = returns[-window:]
            total = fsum(selected)
            quadratic = fsum(value * value for value in selected)
            absolute = fsum(abs(value) for value in selected)
            direction = 1 if total > 0 else -1 if total < 0 else 0
            sigma = sqrt(quadratic / window) if quadratic > 0 else 0.0
            normalized = total / sqrt(quadratic) if quadratic > 0 else 0.0
            efficiency = abs(total) / absolute if absolute > 0 else 0.0
            persistence = (sum((value > 0 if direction > 0 else value < 0) for value in selected) / window
                           if direction else 0.5)
            lookback_days = window * cfg.interval_minutes / 1440.0
            measurements.append(MomentumMeasurement(
                lookback_bars=window,
                cumulative_log_return=total,
                return_per_day=total / lookback_days,
                quadratic_variation=quadratic,
                realized_rms_per_bar=sigma,
                normalized_momentum=normalized,
                directional_efficiency=efficiency,
                directional_persistence=persistence,
            ))
        table = {item.lookback_bars: item for item in measurements}
        short = table[cfg.acceleration_short_bars]
        long = table[cfg.acceleration_long_bars]
        acceleration = (short.cumulative_log_return
                        - cfg.acceleration_short_bars / cfg.acceleration_long_bars * long.cumulative_log_return)
        acceleration = acceleration / sqrt(long.quadratic_variation) if long.quadratic_variation > 0 else 0.0
        # Agreement is defined against the declared 7-day reference, not the
        # unrelated short acceleration window.
        reference = table[cfg.agreement_reference_bars].cumulative_log_return
        reference_sign = 1 if reference > 0 else -1 if reference < 0 else 0
        signs = [1 if table[window].cumulative_log_return > 0 else
                 -1 if table[window].cumulative_log_return < 0 else 0
                 for window in cfg.agreement_windows_bars]
        agreement = (sum(sign == reference_sign for sign in signs if sign != 0) / len([sign for sign in signs if sign != 0])
                     if reference_sign and any(sign != 0 for sign in signs) else 0.0)
        values = [value for item in measurements for value in (
            item.cumulative_log_return, item.return_per_day, item.quadratic_variation,
            item.realized_rms_per_bar, item.normalized_momentum,
            item.directional_efficiency, item.directional_persistence,
        )] + [acceleration, agreement]
        if not all(isfinite(value) for value in values):
            raise ValueError("momentum calculation produced a non-finite value")
        last = tail[-1]
        return MomentumSnapshot(
            as_of=last.timestamp,
            available_at=availability_time(last, cfg.interval_minutes),
            interval_minutes=cfg.interval_minutes,
            measurements=tuple(measurements),
            acceleration=acceleration,
            multi_timeframe_agreement=agreement,
        )
