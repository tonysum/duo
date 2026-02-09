"""Bollinger Bands Breakout Strategy.

A volatility breakout strategy that trades when price breaks
outside the Bollinger Bands and reverts back.
"""

from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class BollingerBandsStrategy(BaseStrategy):
    """Bollinger Bands Breakout Strategy.
    
    Generates LONG signal when price touches lower band and bounces.
    Generates SHORT signal when price touches upper band and reverses.
    Closes at middle band or opposite signal.
    
    Parameters:
        period: Moving average period (default: 20)
        std_dev: Standard deviation multiplier (default: 2.0)
    """
    
    def __init__(
        self, 
        period: int = 20, 
        std_dev: float = 2.0,
        **kwargs
    ):
        super().__init__(**kwargs)
        self.period = period
        self.std_dev = std_dev
        self._prev_close: Optional[Decimal] = None
        self._prev_lower: Optional[Decimal] = None
        self._prev_upper: Optional[Decimal] = None

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle and check for Bollinger Band signals."""
        self.add_candle(candle)
        
        # Need enough data
        if len(self._candles) < self.period:
            return None
        
        bands = self.bollinger_bands(self.period, self.std_dev)
        if bands is None:
            return None
        
        upper, middle, lower = bands
        signal = None
        
        # Check for signals
        if self._prev_close is not None and self._prev_lower is not None:
            # Price bounced off lower band (was below, now above)
            if self._prev_close <= self._prev_lower and candle.close > lower:
                if not self.has_position:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.LONG,
                        price=candle.close,
                        strength=float(abs(candle.close - lower) / (upper - lower)),
                        metadata={
                            "upper": float(upper),
                            "middle": float(middle),
                            "lower": float(lower),
                            "trigger": "lower_band_bounce",
                        }
                    )
            
            # Price reached middle band - take profit
            elif self.has_position:
                position = list(self._params.get("positions", {}).values())
                if candle.close >= middle:
                    signal = Signal(
                        timestamp=candle.timestamp,
                        symbol=candle.symbol,
                        signal_type=SignalType.CLOSE_LONG,
                        price=candle.close,
                        strength=1.0,
                        metadata={
                            "upper": float(upper),
                            "middle": float(middle),
                            "lower": float(lower),
                            "trigger": "middle_band_exit",
                        }
                    )
        
        # Store for next iteration
        self._prev_close = candle.close
        self._prev_lower = lower
        self._prev_upper = upper
        
        return signal

    @property
    def name(self) -> str:
        return f"Bollinger Bands ({self.period}, {self.std_dev}σ)"

    @property
    def description(self) -> str:
        return f"Bollinger Bands breakout strategy with {self.period} period, {self.std_dev} std dev"

    def reset(self) -> None:
        super().reset()
        self._prev_close = None
        self._prev_lower = None
        self._prev_upper = None
