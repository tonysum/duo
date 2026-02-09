"""Dual Moving Average + RSI Combo Strategy.

A combination strategy that uses dual MA for trend direction
and RSI for entry timing.
"""

from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class DualMARSIStrategy(BaseStrategy):
    """Dual Moving Average + RSI Combo Strategy.
    
    Uses EMA crossover to determine trend, then waits for RSI
    confirmation before entering.
    
    Entry conditions:
    - LONG: Fast EMA > Slow EMA (uptrend) AND RSI < 40 (pullback)
    - Exit: Fast EMA < Slow EMA OR RSI > 70
    
    Parameters:
        fast_ema: Fast EMA period (default: 20)
        slow_ema: Slow EMA period (default: 50)
        rsi_period: RSI period (default: 14)
        rsi_entry: RSI level for entry (default: 40)
        rsi_exit: RSI level for exit (default: 70)
    """
    
    def __init__(
        self, 
        fast_ema: int = 20, 
        slow_ema: int = 50,
        rsi_period: int = 14,
        rsi_entry: float = 40,
        rsi_exit: float = 70,
        **kwargs
    ):
        super().__init__(**kwargs)
        self.fast_ema_period = fast_ema
        self.slow_ema_period = slow_ema
        self.rsi_period = rsi_period
        self.rsi_entry = Decimal(str(rsi_entry))
        self.rsi_exit = Decimal(str(rsi_exit))
        self._in_uptrend = False

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle and check for combo signals."""
        self.add_candle(candle)
        
        # Need enough data
        min_periods = max(self.slow_ema_period, self.rsi_period + 1)
        if len(self._candles) < min_periods:
            return None
        
        # Calculate indicators
        fast_ema = self.ema(self.fast_ema_period)
        slow_ema = self.ema(self.slow_ema_period)
        current_rsi = self.rsi(self.rsi_period)
        
        if fast_ema is None or slow_ema is None or current_rsi is None:
            return None
        
        # Determine trend
        in_uptrend = fast_ema > slow_ema
        signal = None
        
        # Entry: Uptrend + RSI pullback
        if in_uptrend and current_rsi < self.rsi_entry:
            if not self.has_position:
                signal = Signal(
                    timestamp=candle.timestamp,
                    symbol=candle.symbol,
                    signal_type=SignalType.LONG,
                    price=candle.close,
                    strength=1.0,
                    metadata={
                        "fast_ema": float(fast_ema),
                        "slow_ema": float(slow_ema),
                        "rsi": float(current_rsi),
                        "trigger": "uptrend_pullback",
                    }
                )
        
        # Exit: Trend reversal OR RSI overbought
        elif self.has_position:
            if not in_uptrend or current_rsi > self.rsi_exit:
                trigger = "trend_reversal" if not in_uptrend else "rsi_overbought"
                signal = Signal(
                    timestamp=candle.timestamp,
                    symbol=candle.symbol,
                    signal_type=SignalType.CLOSE_LONG,
                    price=candle.close,
                    strength=1.0,
                    metadata={
                        "fast_ema": float(fast_ema),
                        "slow_ema": float(slow_ema),
                        "rsi": float(current_rsi),
                        "trigger": trigger,
                    }
                )
        
        self._in_uptrend = in_uptrend
        return signal

    @property
    def name(self) -> str:
        return f"Dual MA+RSI ({self.fast_ema_period}/{self.slow_ema_period}, RSI {self.rsi_period})"

    @property
    def description(self) -> str:
        return "Combined EMA trend + RSI timing strategy"

    def reset(self) -> None:
        super().reset()
        self._in_uptrend = False
