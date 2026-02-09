"""Surge Short Strategy - 卖量暴涨做空策略.

基于小时主动卖量暴涨信号的做空策略。
当某币种小时卖量达到昨日平均小时卖量的多倍时，触发做空信号。

特点：
- 信号驱动（非K线驱动）
- 3级动态止盈 (强势33%, 中等21%, 弱势10%)
- 18% 止损
- 72小时强制平仓
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class CoinStrength(str, Enum):
    """Coin strength classification for dynamic take-profit."""
    STRONG = "strong"    # 33% TP
    MEDIUM = "medium"    # 21% TP
    WEAK = "weak"        # 10% TP


@dataclass
class SurgeSignal:
    """A surge signal from the scanner."""
    symbol: str
    timestamp: datetime
    price: Decimal
    surge_ratio: float
    hourly_sell_volume: Decimal
    daily_avg_sell_volume: Decimal
    metadata: dict = field(default_factory=dict)


@dataclass  
class SurgePosition:
    """Extended position info for surge short strategy."""
    symbol: str
    side: str  # "short"
    entry_price: Decimal
    entry_time: datetime
    size: Decimal
    signal: SurgeSignal
    
    # Dynamic take-profit tracking
    strength: CoinStrength = CoinStrength.STRONG
    tp_pct: Decimal = Decimal("0.33")
    strength_evaluated_2h: bool = False
    strength_evaluated_12h: bool = False
    
    # Price tracking
    max_price_since_entry: Decimal = Decimal("0")
    min_price_since_entry: Decimal = Decimal("999999999")


class SurgeShortStrategy(BaseStrategy):
    """Surge Short Strategy - 卖量暴涨做空策略.
    
    信号来源：SurgeScanner 扫描的卖量暴涨信号
    
    Parameters:
        stop_loss_pct: 止损百分比 (default: 0.18 = 18%)
        strong_tp_pct: 强势币止盈 (default: 0.33 = 33%)
        medium_tp_pct: 中等币止盈 (default: 0.21 = 21%)
        weak_tp_pct: 弱势币止盈 (default: 0.10 = 10%)
        max_hold_hours: 最大持仓时间 (default: 72)
        strength_eval_2h_threshold: 2h强弱判断阈值 (default: 0.60)
        strength_eval_12h_threshold: 12h强弱判断阈值 (default: 0.025)
    """
    
    def __init__(
        self,
        stop_loss_pct: Decimal = Decimal("0.18"),
        strong_tp_pct: Decimal = Decimal("0.33"),
        medium_tp_pct: Decimal = Decimal("0.21"),
        weak_tp_pct: Decimal = Decimal("0.10"),
        max_hold_hours: int = 72,
        strength_eval_2h_threshold: float = 0.60,
        strength_eval_12h_threshold: Decimal = Decimal("0.025"),
        **kwargs
    ):
        super().__init__(**kwargs)
        
        # Stop loss
        self.stop_loss_pct = stop_loss_pct
        
        # Take profit tiers
        self.strong_tp_pct = strong_tp_pct
        self.medium_tp_pct = medium_tp_pct
        self.weak_tp_pct = weak_tp_pct
        
        # Time limits
        self.max_hold_hours = max_hold_hours
        
        # Strength evaluation thresholds
        self.strength_eval_2h_threshold = strength_eval_2h_threshold  # 60% of candles
        self.strength_eval_12h_threshold = strength_eval_12h_threshold  # 2.5% gain
        
        # Position tracking (for signal-driven mode)
        self._surge_position: Optional[SurgePosition] = None
        self._signal: Optional[SurgeSignal] = None

    def set_signal(self, signal: SurgeSignal) -> None:
        """Set the surge signal that triggered this position.
        
        Called by SignalEngine before processing candles.
        """
        self._signal = signal

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle for open position management.
        
        For SurgeShortStrategy, entries are signal-driven (not candle-driven).
        This method handles:
        1. Entry execution when signal is set
        2. Dynamic strength evaluation
        3. Stop loss / Take profit checks
        4. Max hold time enforcement
        """
        self.add_candle(candle)
        
        # Entry: signal-driven
        if self._signal is not None and not self.has_position:
            # Create entry signal
            entry_signal = Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.SHORT,
                price=candle.close,
                strength=1.0,
                metadata={
                    "surge_ratio": self._signal.surge_ratio,
                    "signal_time": self._signal.timestamp.isoformat(),
                    "trigger": "sell_volume_surge",
                }
            )
            self._signal = None  # Clear signal after use
            return entry_signal
        
        # No position, nothing to do
        if not self.has_position or self._entry_price is None or self._entry_time is None:
            return None
        
        # Update price tracking
        if self._surge_position:
            if candle.high > self._surge_position.max_price_since_entry:
                self._surge_position.max_price_since_entry = candle.high
            if candle.low < self._surge_position.min_price_since_entry:
                self._surge_position.min_price_since_entry = candle.low
        
        # Check exit conditions
        return self._check_exit_conditions(candle)

    def _check_exit_conditions(self, candle: OHLCV) -> Optional[Signal]:
        """Check all exit conditions for short position."""
        if self._entry_price is None or self._entry_time is None:
            return None
        
        current_price = candle.close
        entry_price = self._entry_price
        
        # 1. Max hold time check (highest priority)
        hold_hours = (candle.timestamp - self._entry_time).total_seconds() / 3600
        if hold_hours >= self.max_hold_hours:
            return Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.CLOSE_SHORT,
                price=current_price,
                strength=1.0,
                metadata={
                    "trigger": "max_hold_time",
                    "hold_hours": hold_hours,
                }
            )
        
        # 2. Stop loss check (price increased too much)
        # For SHORT: stop loss when price goes UP
        stop_loss_price = entry_price * (1 + self.stop_loss_pct)
        if candle.high >= stop_loss_price:
            return Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.CLOSE_SHORT,
                price=stop_loss_price,  # Use stop price, not market price
                strength=1.0,
                metadata={
                    "trigger": "stop_loss",
                    "stop_loss_pct": float(self.stop_loss_pct),
                }
            )
        
        # 3. Dynamic take profit evaluation
        tp_pct = self._get_dynamic_take_profit(candle)
        
        # 4. Take profit check (price decreased enough)
        # For SHORT: take profit when price goes DOWN
        take_profit_price = entry_price * (1 - tp_pct)
        if candle.low <= take_profit_price:
            strength = self._surge_position.strength if self._surge_position else CoinStrength.STRONG
            return Signal(
                timestamp=candle.timestamp,
                symbol=candle.symbol,
                signal_type=SignalType.CLOSE_SHORT,
                price=take_profit_price,  # Use TP price, not market price
                strength=1.0,
                metadata={
                    "trigger": "take_profit",
                    "take_profit_pct": float(tp_pct),
                    "coin_strength": strength.value,
                }
            )
        
        return None

    def _get_dynamic_take_profit(self, candle: OHLCV) -> Decimal:
        """Calculate dynamic take-profit based on coin strength.
        
        Three tiers:
        - Strong (default): 33% TP
        - Medium (2h weak): 21% TP  
        - Weak (12h weak): 10% TP
        
        Strength is evaluated at 2h and 12h marks.
        """
        if self._entry_time is None:
            return self.strong_tp_pct
        
        hold_hours = (candle.timestamp - self._entry_time).total_seconds() / 3600
        
        # Initialize position tracking if needed
        if self._surge_position is None:
            self._surge_position = SurgePosition(
                symbol=candle.symbol,
                side="short",
                entry_price=self._entry_price or candle.close,
                entry_time=self._entry_time,
                size=Decimal("1"),  # Placeholder
                signal=self._signal or SurgeSignal(
                    symbol=candle.symbol,
                    timestamp=candle.timestamp,
                    price=candle.close,
                    surge_ratio=0,
                    hourly_sell_volume=Decimal("0"),
                    daily_avg_sell_volume=Decimal("0"),
                ),
            )
        
        pos = self._surge_position
        
        # 2h evaluation: check if coin is weak (not dropping much)
        if hold_hours >= 2 and not pos.strength_evaluated_2h:
            pos.strength_evaluated_2h = True
            
            # Get recent 5m candles (simplified: use hourly data as proxy)
            # In full implementation, would query 5m data
            # For SHORT: "weak" means price NOT dropping (going up is bad)
            recent_candles = list(self._candles)[-24:]  # ~2h of 5m candles
            if len(recent_candles) >= 8:
                # Count candles where price dropped > 1.5%
                drop_count = 0
                for c in recent_candles:
                    pct_change = (c.close - c.open) / c.open
                    if pct_change < Decimal("-0.015"):  # Dropped > 1.5%
                        drop_count += 1
                
                drop_ratio = drop_count / len(recent_candles)
                if drop_ratio < self.strength_eval_2h_threshold:
                    # Less than 60% candles dropped → Medium strength
                    pos.strength = CoinStrength.MEDIUM
                    pos.tp_pct = self.medium_tp_pct
        
        # 12h evaluation: check if still weak
        if hold_hours >= 12 and not pos.strength_evaluated_12h:
            pos.strength_evaluated_12h = True
            
            # Check 12h price change
            if self._entry_price:
                price_change = (candle.close - self._entry_price) / self._entry_price
                # For SHORT: positive price change means losing
                if price_change > self.strength_eval_12h_threshold:
                    # Price went UP more than 2.5% → Weak coin
                    pos.strength = CoinStrength.WEAK
                    pos.tp_pct = self.weak_tp_pct
        
        return pos.tp_pct

    def on_position_open(self, signal: SurgeSignal, entry_price: Decimal, 
                         entry_time: datetime, size: Decimal) -> None:
        """Called when a position is opened.
        
        Initialize position tracking for dynamic TP.
        """
        self._surge_position = SurgePosition(
            symbol=signal.symbol,
            side="short",
            entry_price=entry_price,
            entry_time=entry_time,
            size=size,
            signal=signal,
            max_price_since_entry=entry_price,
            min_price_since_entry=entry_price,
        )
        self._entry_price = entry_price
        self._entry_time = entry_time
        self._position_open = True

    @property
    def name(self) -> str:
        return f"Surge Short (SL:{self.stop_loss_pct:.0%}, TP:{self.strong_tp_pct:.0%}/{self.medium_tp_pct:.0%}/{self.weak_tp_pct:.0%})"

    @property
    def description(self) -> str:
        return (
            f"卖量暴涨做空策略 - "
            f"止损{self.stop_loss_pct:.0%}, "
            f"动态止盈(强{self.strong_tp_pct:.0%}/中{self.medium_tp_pct:.0%}/弱{self.weak_tp_pct:.0%}), "
            f"最大持仓{self.max_hold_hours}小时"
        )

    def reset(self) -> None:
        """Reset strategy state."""
        super().reset()
        self._surge_position = None
        self._signal = None
