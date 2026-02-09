"""Trading strategies module."""

from backend.strategies.base import BaseStrategy
from backend.strategies.sma_cross import SMACrossStrategy
from backend.strategies.rsi_strategy import RSIStrategy
from backend.strategies.bollinger_strategy import BollingerBandsStrategy
from backend.strategies.macd_strategy import MACDStrategy
from backend.strategies.dual_ma_rsi import DualMARSIStrategy
from backend.strategies.surge_short_v2 import SurgeShortV2Strategy

__all__ = [
    "BaseStrategy",
    "SMACrossStrategy",
    "RSIStrategy",
    "BollingerBandsStrategy",
    "MACDStrategy",
    "DualMARSIStrategy",
    "SurgeShortV2Strategy",
]
