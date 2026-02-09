"""MACD Crossover Strategy.

A trend-following strategy based on MACD line crossing the signal line.
"""

from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class MACDStrategy(BaseStrategy):
    """MACD Crossover Strategy.
    
    Generates LONG signal when MACD line crosses above signal line.
    Generates exit signal when MACD line crosses below signal line.
    
    Parameters:
        fast_period: Fast EMA period (default: 12)
        slow_period: Slow EMA period (default: 26)
        signal_period: Signal line period (default: 9)
    """
    
    def __init__(
        self, 
        fast_period: int = 12, 
        slow_period: int = 26,
        signal_period: int = 9,
        **kwargs
    ):
        super().__init__(**kwargs)
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.signal_period = signal_period
        self._macd_history: list[Decimal] = []
        self._prev_macd: Optional[Decimal] = None
        self._prev_signal: Optional[Decimal] = None

    def _calculate_macd(self) -> Optional[tuple[Decimal, Decimal, Decimal]]:
        """Calculate MACD, signal line, and histogram."""
        closes = self.closes
        if len(closes) < self.slow_period + self.signal_period:
            return None
        
        # Calculate EMAs
        fast_ema = self._ema(closes, self.fast_period)
        slow_ema = self._ema(closes, self.slow_period)
        
        if fast_ema is None or slow_ema is None:
            return None
        
        # MACD line
        macd_line = fast_ema - slow_ema
        self._macd_history.append(macd_line)
        
        # Keep only what we need
        if len(self._macd_history) > self.signal_period + 10:
            self._macd_history = self._macd_history[-self.signal_period - 10:]
        
        # Signal line (EMA of MACD)
        if len(self._macd_history) < self.signal_period:
            return None
        
        signal_line = self._ema(self._macd_history, self.signal_period)
        if signal_line is None:
            return None
        
        histogram = macd_line - signal_line
        
        return macd_line, signal_line, histogram

    def _ema(self, data: list[Decimal], period: int) -> Optional[Decimal]:
        """Calculate EMA."""
        if len(data) < period:
            return None
        
        multiplier = Decimal(2) / (period + 1)
        ema = data[0]
        for value in data[1:]:
            ema = (value - ema) * multiplier + ema
        return ema

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle and check for MACD crossover."""
        self.add_candle(candle)
        
        result = self._calculate_macd()
        if result is None:
            return None
        
        macd_line, signal_line, histogram = result
        signal = None
        
        # Check for crossover
        if self._prev_macd is not None and self._prev_signal is not None:
            # Bullish crossover: MACD crosses above signal
            if self._prev_macd <= self._prev_signal and macd_line > signal_line:
                if not self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "macd": float(macd_line),
                            "signal": float(signal_line),
                            "histogram": float(histogram),
                            "crossover": "bullish",
                        }
                    )
            
            # Bearish crossover: MACD crosses below signal
            elif self._prev_macd >= self._prev_signal and macd_line < signal_line:
                if self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.CLOSE_LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "macd": float(macd_line),
                            "signal": float(signal_line),
                            "histogram": float(histogram),
                            "crossover": "bearish",
                        }
                    )
        
        self._prev_macd = macd_line
        self._prev_signal = signal_line
        
        return signal

    @property
    def name(self) -> str:
        return f"MACD ({self.fast_period}/{self.slow_period}/{self.signal_period})"

    @property
    def description(self) -> str:
        return f"MACD crossover strategy"

    def reset(self) -> None:
        super().reset()
        self._macd_history = []
        self._prev_macd = None
        self._prev_signal = None
