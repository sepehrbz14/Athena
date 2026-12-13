from __future__ import annotations

from datetime import timedelta, timezone
from math import isfinite
from typing import Sequence

from ..models import Candle


def validate_candles(candles: Sequence[Candle], interval_minutes: int) -> None:
    if interval_minutes <= 0:
        raise ValueError("interval_minutes must be positive")
    if not candles:
        raise ValueError("at least one candle is required")
    expected = timedelta(minutes=interval_minutes)
    previous = None
    for candle in candles:
        stamp = candle.timestamp
        if stamp.tzinfo is None or stamp.utcoffset() != timedelta(0):
            raise ValueError("candle timestamps must be timezone-aware UTC")
        values = (candle.open, candle.high, candle.low, candle.close)
        if any(not isfinite(value) or value <= 0 for value in values):
            raise ValueError("OHLC values must be finite")
        if candle.low > min(candle.open, candle.close) or candle.high < max(candle.open, candle.close):
            raise ValueError("invalid OHLC bounds")
        if candle.volume is not None and (not isfinite(candle.volume) or candle.volume < 0):
            raise ValueError("volume must be finite and nonnegative")
        if int(stamp.timestamp()) % (interval_minutes * 60) != 0:
            raise ValueError("candle timestamp is not aligned to the interval")
        if previous is not None and stamp - previous != expected:
            raise ValueError("candles must be ordered, unique, and contiguous")
        previous = stamp


def availability_time(candle: Candle, interval_minutes: int):
    return candle.timestamp.astimezone(timezone.utc) + timedelta(minutes=interval_minutes)
