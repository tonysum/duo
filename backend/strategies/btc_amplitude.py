"""BTC Amplitude Predictor — pure strategy logic.

Detects price swing completions across 5 amplitude levels, then waits for
consolidation + breakout confirmation before entering a trade.

No database access here — all data is passed in as plain Python lists/dicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


# ---------------------------------------------------------------------------
# Candle (minimal, no pandas)
# ---------------------------------------------------------------------------

@dataclass
class Candle:
    """A single OHLCV candle."""
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def amplitude(self) -> float:
        """(high - low) / low * 100"""
        return (self.high - self.low) / self.low * 100 if self.low > 0 else 0.0

    @property
    def hour_pct(self) -> float:
        """(close - open) / open * 100"""
        return (self.close - self.open) / self.open * 100 if self.open > 0 else 0.0


# ---------------------------------------------------------------------------
# Amplitude level definition
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeLevel:
    """Parameters for one amplitude tier."""
    key: str
    name: str
    amplitude: float           # Window swing threshold (%)
    confirm: float             # Breakout confirmation threshold (%)
    target: float              # Take-profit (%) from entry price
    leverage: float            # Leverage multiplier
    stop_loss_pct: float       # Stop-loss (%) from entry price
    invest_ratio: float        # Fraction of capital to invest

    # Optional extra conditions
    daily_amp_threshold: Optional[float] = None
    hourly_amp_threshold: Optional[float] = None
    hourly_count_threshold: Optional[dict] = None   # {'count': N, 'amp': X}


# ---------------------------------------------------------------------------
# Trade record
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeTrade:
    """A single trade signal + result."""
    entry_time: datetime
    entry_price: float
    base_price: float
    direction: str             # 'long' | 'short'
    level: str                 # amplitude level key
    target_pct: float
    target_price: float
    leverage: float
    status: str = "pending"    # pending | filled | cancelled
    result: str = "pending"    # pending | success | failed | cancelled

    # Filled after analysis
    filled_time: Optional[datetime] = None
    exit_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    holding_hours: Optional[int] = None
    actual_pct: float = 0.0
    profit_pct: float = 0.0
    profit_amount: float = 0.0
    capital_after: float = 0.0
    stop_loss_pct: float = 0.0
    stop_loss_price: float = 0.0
    invest_amount: float = 0.0
    position_size: float = 0.0


# ---------------------------------------------------------------------------
# Strategy
# ---------------------------------------------------------------------------

DEFAULT_AMPLITUDE_LEVELS: list[AmplitudeLevel] = [
    AmplitudeLevel(
        key="micro", name="微幅",
        amplitude=5.4, confirm=1.4, target=4.0, leverage=15, stop_loss_pct=4.3,
        invest_ratio=0.25,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="small", name="小幅",
        amplitude=6.9, confirm=3.789, target=3.11, leverage=1, stop_loss_pct=3.11,
        invest_ratio=0.00000000001,
        daily_amp_threshold=None, hourly_amp_threshold=None,
        hourly_count_threshold={"count": 5, "amp": 3.0},
    ),
    AmplitudeLevel(
        key="medium", name="中幅",
        amplitude=8.7, confirm=8.0, target=0.7, leverage=12, stop_loss_pct=7.0,
        invest_ratio=0.25,
        daily_amp_threshold=None, hourly_amp_threshold=5.0,
    ),
    AmplitudeLevel(
        key="large", name="大幅",
        amplitude=17.0, confirm=4.5, target=6.0, leverage=13, stop_loss_pct=6.0,
        invest_ratio=0.25,
        daily_amp_threshold=12.0, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="huge", name="巨幅",
        amplitude=45.0, confirm=17.0, target=28.0, leverage=5, stop_loss_pct=17.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
]


class BTCAmplitudeStrategy:
    """Pure strategy logic — no DB access.

    The engine feeds candle data in; this class decides what to do.
    """

    def __init__(
        self,
        amplitude_levels: Optional[list[AmplitudeLevel]] = None,
        cooling_period_hours: int = 10,
        consolidation_hours: int = 4,
        consolidation_threshold: float = 1.3,
        cycle_days: int = 15,
    ):
        # Sort levels by amplitude descending (largest first, for matching)
        self.levels: list[AmplitudeLevel] = sorted(
            amplitude_levels or DEFAULT_AMPLITUDE_LEVELS,
            key=lambda x: x.amplitude,
            reverse=True,
        )
        self.level_map: dict[str, AmplitudeLevel] = {lv.key: lv for lv in self.levels}

        self.cooling_period_hours = cooling_period_hours
        self.consolidation_hours = consolidation_hours
        self.consolidation_threshold = consolidation_threshold
        self.cycle_days = cycle_days

    # ------------------------------------------------------------------
    # Signal detection
    # ------------------------------------------------------------------

    def detect_swing_completion(
        self,
        window: list[Candle],        # Last 25 candles (idx-24 .. idx inclusive)
        daily_amp: Optional[float],  # Today's daily candle amplitude (%)
    ) -> Optional[tuple[str, str, float]]:
        """Check if a swing has completed in the 24h window.

        Returns (level_key, direction, swing_pct) or None.
        direction: 'up' | 'down'
        """
        if len(window) < 25:
            return None

        current_price = window[-1].close
        max_price = max(c.high for c in window)
        min_price = min(c.low for c in window)

        up_swing = (max_price - min_price) / min_price * 100
        down_from_high = (max_price - current_price) / max_price * 100
        up_from_low = (current_price - min_price) / min_price * 100

        for lv in self.levels:  # largest first
            matched = False

            # Condition 1: window swing amplitude
            if up_swing >= lv.amplitude:
                matched = True

            # Condition 2: daily amplitude
            if lv.daily_amp_threshold and daily_amp is not None:
                if daily_amp >= lv.daily_amp_threshold:
                    matched = True

            # Condition 3: any single hourly amplitude in window
            if lv.hourly_amp_threshold:
                if any(c.amplitude >= lv.hourly_amp_threshold for c in window):
                    matched = True

            # Condition 4: count of high-amplitude hours
            if lv.hourly_count_threshold:
                cnt = lv.hourly_count_threshold["count"]
                amp = lv.hourly_count_threshold["amp"]
                if sum(1 for c in window if c.amplitude >= amp) >= cnt:
                    matched = True

            if matched:
                if down_from_high < 2.0:
                    return lv.key, "up", up_swing
                elif up_from_low < 2.0:
                    return lv.key, "down", up_swing

        return None

    def check_consolidation(self, recent: list[Candle]) -> bool:
        """Return True if the last N candles form a tight consolidation."""
        if len(recent) < self.consolidation_hours:
            return False
        window = recent[-self.consolidation_hours:]
        w_high = max(c.high for c in window)
        w_low = min(c.low for c in window)
        w_amp = (w_high - w_low) / w_low * 100 if w_low > 0 else 999.0
        return w_amp < self.consolidation_threshold

    # ------------------------------------------------------------------
    # Entry / exit helpers
    # ------------------------------------------------------------------

    def breakout_pct(self, current_price: float, base_price: float) -> float:
        """Signed % change from base price."""
        return (current_price - base_price) / base_price * 100

    def should_enter_long(self, change_pct: float, level_key: str) -> bool:
        lv = self.level_map[level_key]
        return change_pct >= lv.confirm

    def should_enter_short(self, change_pct: float, level_key: str) -> bool:
        lv = self.level_map[level_key]
        return change_pct <= -lv.confirm

    def calculate_tp_sl(
        self,
        entry_price: float,
        direction: str,
        level_key: str,
    ) -> tuple[float, float]:
        """Return (tp_price, sl_price)."""
        lv = self.level_map[level_key]
        if direction == "long":
            tp = entry_price * (1 + lv.target / 100)
            sl = entry_price * (1 - lv.stop_loss_pct / 100)
        else:
            tp = entry_price * (1 - lv.target / 100)
            sl = entry_price * (1 + lv.stop_loss_pct / 100)
        return tp, sl

    def calculate_profit(
        self,
        invest_amount: float,
        result: str,           # 'target' | 'stop_loss'
        level_key: str,
    ) -> float:
        """Return signed profit amount (positive = profit, negative = loss)."""
        lv = self.level_map[level_key]
        leverage = lv.leverage
        if result == "target":
            return invest_amount * (lv.target * leverage / 100)
        else:
            return -invest_amount * (lv.stop_loss_pct * leverage / 100)


    def invest_amount(self, capital: float, level_key: str) -> float:
        lv = self.level_map[level_key]
        return capital * lv.invest_ratio

    # ------------------------------------------------------------------
    # 5m TP/SL priority logic (ported directly from original)
    # ------------------------------------------------------------------

    @staticmethod
    def resolve_5m_priority(
        candles_5m: list[Candle],
        tp_price: float,
        sl_price: float,
        direction: str,
    ) -> tuple[Optional[str], Optional[datetime]]:
        """Scan 5m candles to find which of TP/SL triggers first.

        Returns ('target'|'stop_loss'|None, exit_time|None).
        """
        for c in candles_5m:
            if direction == "long":
                hit_tp = c.high >= tp_price
                hit_sl = c.low <= sl_price
            else:
                hit_tp = c.low <= tp_price
                hit_sl = c.high >= sl_price

            if hit_tp and not hit_sl:
                return "target", c.open_time
            elif hit_sl and not hit_tp:
                return "stop_loss", c.open_time
            elif hit_tp and hit_sl:
                # Same candle — use open price proximity to decide
                dist_tp = abs(c.open - tp_price)
                dist_sl = abs(c.open - sl_price)
                if dist_tp < dist_sl:
                    return "target", c.open_time
                else:
                    return "stop_loss", c.open_time

        return None, None

    @staticmethod
    def resolve_1h_priority(
        candles_1h: list[Candle],
        tp_price: float,
        sl_price: float,
        direction: str,
    ) -> tuple[Optional[str], Optional[int], Optional[datetime]]:
        """Scan 1h candles to find first TP/SL hour.

        Returns ('target'|'stop_loss'|None, candle_index|None, candle_time|None).
        """
        tp_idx: Optional[int] = None
        sl_idx: Optional[int] = None

        for i, c in enumerate(candles_1h):
            if direction == "long":
                if sl_idx is None and c.low <= sl_price:
                    sl_idx = i
                if tp_idx is None and c.high >= tp_price:
                    tp_idx = i
            else:
                if sl_idx is None and c.high >= sl_price:
                    sl_idx = i
                if tp_idx is None and c.low <= tp_price:
                    tp_idx = i

            if tp_idx is not None and sl_idx is not None:
                break

        if tp_idx is None and sl_idx is None:
            return None, None, None
        if tp_idx is None:
            return "stop_loss", sl_idx, candles_1h[sl_idx].open_time
        if sl_idx is None:
            return "target", tp_idx, candles_1h[tp_idx].open_time
        if sl_idx < tp_idx:
            return "stop_loss", sl_idx, candles_1h[sl_idx].open_time
        if tp_idx < sl_idx:
            return "target", tp_idx, candles_1h[tp_idx].open_time
        # Same hour — need 5m resolution (caller handles this)
        return "same_hour", tp_idx, candles_1h[tp_idx].open_time
