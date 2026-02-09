"""Simple Moving Average Crossover Strategy.

A classic trend-following strategy that generates signals when
a fast moving average crosses above/below a slow moving average.
"""

from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.core.params import ParameterRange
from backend.strategies.base import BaseStrategy


class SMACrossStrategy(BaseStrategy):
    """SMA Crossover Strategy.
    
    Generates LONG signal when fast SMA crosses above slow SMA.
    Generates SHORT signal when fast SMA crosses below slow SMA.
    
    Parameters:
        fast_period: Fast SMA period (default: 10)
        slow_period: Slow SMA period (default: 30)
    """
    
    # Parameter ranges for optimization
    PARAM_RANGES = [
        ParameterRange("fast_period", 5, 30, 5, int),
        ParameterRange("slow_period", 20, 80, 10, int),
    ]
    
    def __init__(self, fast_period: int = 10, slow_period: int = 30, **kwargs):
        super().__init__(**kwargs)
        self.fast_period = fast_period
        self.slow_period = slow_period
        self._prev_fast: Optional[Decimal] = None
        self._prev_slow: Optional[Decimal] = None

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle and check for crossover."""
        self.add_candle(candle)
        
        # Need enough data
        if len(self._candles) < self.slow_period:
            return None
        
        # Calculate current SMAs
        fast_sma = self.sma(self.fast_period)
        slow_sma = self.sma(self.slow_period)
        
        if fast_sma is None or slow_sma is None:
            return None
        
        signal = None
        
        # Check for crossover (need previous values)
        if self._prev_fast is not None and self._prev_slow is not None:
            # Bullish crossover: fast crosses above slow
            if self._prev_fast <= self._prev_slow and fast_sma > slow_sma:
                if not self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "fast_sma": float(fast_sma),
                            "slow_sma": float(slow_sma),
                            "crossover": "bullish",
                        }
                    )
            
            # Bearish crossover: fast crosses below slow
            elif self._prev_fast >= self._prev_slow and fast_sma < slow_sma:
                if self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.CLOSE_LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "fast_sma": float(fast_sma),
                            "slow_sma": float(slow_sma),
                            "crossover": "bearish",
                        }
                    )
        
        # Store for next iteration
        self._prev_fast = fast_sma
        self._prev_slow = slow_sma
        
        return signal

    @property
    def name(self) -> str:
        return f"SMA Cross ({self.fast_period}/{self.slow_period})"

    @property
    def description(self) -> str:
        return f"SMA crossover strategy with {self.fast_period}/{self.slow_period} periods"

    def reset(self) -> None:
        super().reset()
        self._prev_fast = None
        self._prev_slow = None
