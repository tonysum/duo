"""Base strategy class for all trading strategies.

All custom strategies should inherit from BaseStrategy and implement
the required methods.
"""

from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime
from decimal import Decimal
from typing import ClassVar, Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.core.params import ParameterRange


class BaseStrategy(ABC):
    """Abstract base class for trading strategies.
    
    Provides common functionality and defines the interface
    that all strategies must implement.
    
    Example:
        class MyStrategy(BaseStrategy):
            PARAM_RANGES = [
                ParameterRange("fast_period", 5, 20, 5, int),
            ]
            
            def on_candle(self, candle: OHLCV) -> Optional[Signal]:
                # Your logic here
                return None
    """
    
    # Optional parameter ranges for optimization (override in subclasses)
    PARAM_RANGES: ClassVar[list[ParameterRange] | None] = None
    
    def __init__(self, max_history: int = 500, **params):
        """Initialize strategy.
        
        Args:
            max_history: Maximum number of candles to keep in history
            **params: Strategy-specific parameters
        """
        self._candles: deque[OHLCV] = deque(maxlen=max_history)
        self._params = params
        self._position_open = False
        self._entry_price: Optional[Decimal] = None
        self._entry_time: Optional[datetime] = None

    @property
    def candles(self) -> list[OHLCV]:
        """Get candle history as list."""
        return list(self._candles)
    
    @property
    def closes(self) -> list[Decimal]:
        """Get list of close prices."""
        return [c.close for c in self._candles]
    
    @property
    def highs(self) -> list[Decimal]:
        """Get list of high prices."""
        return [c.high for c in self._candles]
    
    @property
    def lows(self) -> list[Decimal]:
        """Get list of low prices."""
        return [c.low for c in self._candles]
    
    @property
    def volumes(self) -> list[Decimal]:
        """Get list of volumes."""
        return [c.volume for c in self._candles]

    @property
    def latest(self) -> Optional[OHLCV]:
        """Get the most recent candle."""
        return self._candles[-1] if self._candles else None

    @property
    def has_position(self) -> bool:
        """Check if strategy has an open position."""
        return self._position_open

    def add_candle(self, candle: OHLCV) -> None:
        """Add a candle to history."""
        self._candles.append(candle)

    def set_position(self, is_open: bool, price: Optional[Decimal] = None, 
                     timestamp: Optional[datetime] = None) -> None:
        """Update position state (called by backtest engine)."""
        self._position_open = is_open
        if is_open:
            self._entry_price = price
            self._entry_time = timestamp
        else:
            self._entry_price = None
            self._entry_time = None

    # ========================
    # Technical Indicators
    # ========================

    def sma(self, period: int, source: Optional[list[Decimal]] = None) -> Optional[Decimal]:
        """Simple Moving Average.
        
        Args:
            period: Number of periods
            source: Price series (default: closes)
            
        Returns:
            SMA value or None if insufficient data
        """
        source = source or self.closes
        if len(source) < period:
            return None
        return sum(source[-period:], Decimal(0)) / Decimal(period)

    def ema(self, period: int, source: Optional[list[Decimal]] = None) -> Optional[Decimal]:
        """Exponential Moving Average.
        
        Args:
            period: Number of periods
            source: Price series (default: closes)
            
        Returns:
            EMA value or None if insufficient data
        """
        source = source or self.closes
        if len(source) < period:
            return None
        
        multiplier = Decimal(2) / (period + 1)
        ema = source[0]
        for price in source[1:]:
            ema = (price - ema) * multiplier + ema
        return ema

    def rsi(self, period: int = 14) -> Optional[Decimal]:
        """Relative Strength Index.
        
        Args:
            period: RSI period
            
        Returns:
            RSI value (0-100) or None if insufficient data
        """
        closes = self.closes
        if len(closes) < period + 1:
            return None
        
        gains = []
        losses = []
        
        for i in range(1, len(closes)):
            change = closes[i] - closes[i-1]
            if change > 0:
                gains.append(change)
                losses.append(Decimal(0))
            else:
                gains.append(Decimal(0))
                losses.append(abs(change))
        
        avg_gain = sum(gains[-period:], Decimal(0)) / Decimal(period)
        avg_loss = sum(losses[-period:], Decimal(0)) / Decimal(period)
        
        if avg_loss == 0:
            return Decimal(100)
        
        rs = avg_gain / avg_loss
        return Decimal(100) - (Decimal(100) / (Decimal(1) + rs))

    def atr(self, period: int = 14) -> Optional[Decimal]:
        """Average True Range.
        
        Args:
            period: ATR period
            
        Returns:
            ATR value or None if insufficient data
        """
        if len(self._candles) < period + 1:
            return None
        
        candles = self.candles
        true_ranges = []
        
        for i in range(1, len(candles)):
            high = candles[i].high
            low = candles[i].low
            prev_close = candles[i-1].close
            
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close)
            )
            true_ranges.append(tr)
        
        return sum(true_ranges[-period:], Decimal(0)) / Decimal(period)

    def bollinger_bands(self, period: int = 20, std_dev: float = 2.0
                       ) -> Optional[tuple[Decimal, Decimal, Decimal]]:
        """Bollinger Bands.
        
        Args:
            period: MA period
            std_dev: Standard deviation multiplier
            
        Returns:
            Tuple of (upper, middle, lower) bands or None
        """
        closes = self.closes
        if len(closes) < period:
            return None
        
        middle = sum(closes[-period:], Decimal(0)) / Decimal(period)
        
        # Calculate standard deviation
        variance = sum(((x - middle) ** 2 for x in closes[-period:]), Decimal(0)) / Decimal(period)
        std = variance.sqrt()
        
        std_decimal = Decimal(str(std_dev))
        upper = middle + std_decimal * std
        lower = middle - std_decimal * std
        
        return upper, middle, lower

    def macd(self, fast: int = 12, slow: int = 26, signal: int = 9
            ) -> Optional[tuple[Decimal, Decimal, Decimal]]:
        """MACD (Moving Average Convergence Divergence).
        
        Args:
            fast: Fast EMA period
            slow: Slow EMA period
            signal: Signal line period
            
        Returns:
            Tuple of (macd_line, signal_line, histogram) or None
        """
        if len(self._candles) < slow + signal:
            return None
        
        fast_ema = self.ema(fast)
        slow_ema = self.ema(slow)
        
        if fast_ema is None or slow_ema is None:
            return None
        
        macd_line = fast_ema - slow_ema
        
        # Calculate signal line (EMA of MACD)
        # Simplified: just use the MACD value
        signal_line = macd_line  # TODO: Proper signal line calculation
        histogram = macd_line - signal_line
        
        return macd_line, signal_line, histogram

    # ========================
    # Abstract Methods
    # ========================

    @abstractmethod
    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process a new candle and optionally return a signal.
        
        This is the main method where strategy logic is implemented.
        Called for each new candle during backtesting.
        
        Args:
            candle: The new OHLCV candle
            
        Returns:
            A Signal if a trade should be made, None otherwise
        """
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Strategy name."""
        pass

    @property
    def description(self) -> str:
        """Strategy description."""
        return ""

    def on_trade_open(self, signal: Signal) -> None:
        """Called when a trade is opened. Override for custom logic."""
        pass

    def on_trade_close(self, pnl: Decimal) -> None:
        """Called when a trade is closed. Override for custom logic."""
        pass

    def reset(self) -> None:
        """Reset strategy state. Called before each backtest run."""
        self._candles.clear()
        self._position_open = False
        self._entry_price = None
        self._entry_time = None
