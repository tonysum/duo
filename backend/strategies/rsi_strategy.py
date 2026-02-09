"""RSI Overbought/Oversold Strategy.

A mean-reversion strategy that trades based on RSI extremes.
Buys when RSI is oversold, sells when RSI is overbought.
"""

from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class RSIStrategy(BaseStrategy):
    """RSI Overbought/Oversold Strategy.
    
    Generates LONG signal when RSI drops below oversold level.
    Closes position when RSI rises above overbought level.
    
    Parameters:
        rsi_period: RSI calculation period (default: 14)
        oversold: Oversold threshold (default: 30)
        overbought: Overbought threshold (default: 70)
    """
    
    def __init__(
        self, 
        rsi_period: int = 14, 
        oversold: float = 30, 
        overbought: float = 70,
        **kwargs
    ):
        super().__init__(**kwargs)
        self.rsi_period = rsi_period
        self.oversold = Decimal(str(oversold))
        self.overbought = Decimal(str(overbought))
        self._prev_rsi: Optional[Decimal] = None

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle and check for RSI signals."""
        self.add_candle(candle)
        
        # Need enough data
        if len(self._candles) < self.rsi_period + 1:
            return None
        
        current_rsi = self.rsi(self.rsi_period)
        if current_rsi is None:
            return None
        
        signal = None
        
        # Check for signals (need previous RSI for crossover)
        if self._prev_rsi is not None:
            # Oversold crossover (RSI crosses above oversold from below)
            if self._prev_rsi < self.oversold and current_rsi >= self.oversold:
                if not self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "rsi": float(current_rsi),
                            "trigger": "oversold_exit",
                        }
                    )
            
            # Overbought crossover (RSI crosses below overbought from above)
            elif self._prev_rsi > self.overbought and current_rsi <= self.overbought:
                if self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.CLOSE_LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "rsi": float(current_rsi),
                            "trigger": "overbought_exit",
                        }
                    )
        
        self._prev_rsi = current_rsi
        return signal

    @property
    def name(self) -> str:
        return f"RSI ({self.rsi_period}, {self.oversold}/{self.overbought})"

    @property
    def description(self) -> str:
        return f"RSI mean-reversion strategy with period {self.rsi_period}"

    def reset(self) -> None:
        super().reset()
        self._prev_rsi = None
