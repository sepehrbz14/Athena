"""Independent, advisory BTC market-context estimators."""

from .regime import RegimeDetector, RegimeOutput, RegimeState
from .momentum import MomentumConfig, MomentumEstimator, MomentumMeasurement, MomentumSnapshot
from .multi_signal import MultiSignalSnapshot, extract_multisignal
from .trend import TrendConfig, TrendDetector, TrendFeatures, TrendSnapshot, TrendState
from .volatility import VolatilityEstimator, VolatilityForecast

__all__ = [
    "RegimeDetector", "RegimeOutput", "RegimeState",
    "MomentumConfig", "MomentumEstimator", "MomentumMeasurement", "MomentumSnapshot",
    "MultiSignalSnapshot", "extract_multisignal",
    "TrendConfig", "TrendDetector", "TrendFeatures", "TrendSnapshot", "TrendState",
    "VolatilityEstimator", "VolatilityForecast",
]
