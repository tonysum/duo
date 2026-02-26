"""Trading strategies module."""

from backend.strategies.base import BaseStrategy
from backend.strategies.sma_cross import SMACrossStrategy
from backend.strategies.rsi_strategy import RSIStrategy
from backend.strategies.bollinger_strategy import BollingerBandsStrategy
from backend.strategies.macd_strategy import MACDStrategy
from backend.strategies.dual_ma_rsi import DualMARSIStrategy
from backend.strategies.signal_strategy import SignalStrategy, EngineContext
from backend.strategies.hm1l_signal import HM1LSignalStrategy

__all__ = [
    "BaseStrategy",
    "SMACrossStrategy",
    "RSIStrategy",
    "BollingerBandsStrategy",
    "MACDStrategy",
    "DualMARSIStrategy",
    "SignalStrategy",
    "EngineContext",
    "HM1LSignalStrategy",
]
