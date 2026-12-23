"""Causal BTC feature-family snapshot; descriptive only, with no trading authority."""
from __future__ import annotations

from dataclasses import dataclass
from math import fsum, log, sqrt
from typing import Sequence

from ..models import Candle
from ._validation import validate_candles
from .momentum import MomentumEstimator, MomentumSnapshot


@dataclass(frozen=True, slots=True)
class MultiSignalSnapshot:
    as_of: object
    available_at: object
    momentum: tuple[float, ...]
    volatility: tuple[float, ...]
    structure: tuple[float, ...]
    momentum_names: tuple[str, ...]
    volatility_names: tuple[str, ...]
    structure_names: tuple[str, ...]

    def families(self) -> dict[str, tuple[float, ...]]:
        return {"M": self.momentum, "V": self.volatility, "S": self.structure}


def extract_multisignal(candles: Sequence[Candle], *, ewma_lambda: float = 0.94) -> MultiSignalSnapshot:
    """Extract fixed causal M/V/S families from at least 30 days of 15m candles."""
    validate_candles(candles, 15)
    if len(candles) < 2881:
        raise ValueError("insufficient history: need 2881 completed candles")
    if not 0 < ewma_lambda < 1:
        raise ValueError("ewma_lambda must be in (0, 1)")
    tail = candles[-2881:]
    closes = [c.close for c in tail]
    returns = [log(b / a) for a, b in zip(closes, closes[1:])]
    ranges = [(c.high - c.low) / c.close for c in tail[1:]]
    snap: MomentumSnapshot = MomentumEstimator().measure(tail)
    table = snap.by_lookback()
    m = tuple([table[w].cumulative_log_return for w in (96, 288, 672, 1344, 2880)]
              + [table[w].normalized_momentum for w in (96, 288, 672, 1344, 2880)]
              + [table[672].directional_efficiency, table[672].directional_persistence,
                 snap.acceleration, snap.multi_timeframe_agreement])
    rms = {n: sqrt(fsum(r*r for r in returns[-n:]) / n) for n in (96, 672, 2880)}
    var = 0.0
    for r in returns:
        var = ewma_lambda * var + (1 - ewma_lambda) * r * r
    eps = 1e-12
    ratio_1_7 = log(max(rms[96], eps) / max(rms[672], eps))
    ratio_7_30 = log(max(rms[672], eps) / max(rms[2880], eps))
    v = (rms[96], rms[672], rms[2880], sqrt(var), ratio_1_7, ratio_7_30, ratio_1_7-ratio_7_30)
    structures: list[float] = []
    for days in (7, 30):
        period = tail[-days*96:]
        high, low = max(c.high for c in period), min(c.low for c in period)
        structures.extend(((closes[-1]-low)/max(high-low, eps),
                           (closes[-1]-high)/max(closes[-1],eps),
                           (closes[-1]-low)/max(closes[-1],eps)))
    # Breakout reference excludes both the signal candle and the preceding
    # candle whose close is being checked for a failed breakout.
    prior = tail[-(7*96+2):-2]
    prior_high, prior_low = max(c.high for c in prior), min(c.low for c in prior)
    prior_close = tail[-2].close
    current_high, current_low = max(c.high for c in tail[-7*96:]), min(c.low for c in tail[-7*96:])
    structures.extend((ranges[-1] / max(fsum(ranges[-7*96:])/(7*96), eps),
                       float(closes[-1] > prior_high), float(closes[-1] < prior_low),
                       float(prior_close > prior_high and closes[-1] <= prior_high),
                       float(prior_close < prior_low and closes[-1] >= prior_low)))
    last = tail[-1]
    return MultiSignalSnapshot(last.timestamp, snap.available_at, m, v, tuple(structures),
        tuple([f"return_{x}d" for x in (1,3,7,14,30)] + [f"z_{x}d" for x in (1,3,7,14,30)]
              + ["efficiency_7d", "persistence_7d", "acceleration_1d_7d", "agreement"]),
        ("rms_1d", "rms_7d", "rms_30d", "ewma_rms", "expansion_1d_7d", "expansion_7d_30d", "expansion_change"),
        ("range_location_7d", "distance_high_7d", "distance_low_7d", "range_location_30d", "distance_high_30d", "distance_low_30d",
         "range_expansion", "breakout_up", "breakout_down", "failed_up", "failed_down"))
