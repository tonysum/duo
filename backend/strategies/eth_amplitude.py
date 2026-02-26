"""ETH Amplitude Predictor — pure strategy logic (weekly model).

ETH uses a 'weekly model': instead of detecting a real-time swing completion,
it queries the previous 7-day high/low amplitude to determine the current
amplitude level, then waits for consolidation + breakout.

No database access here — all data is passed in as plain Python lists/dicts.
"""

from __future__ import annotations

from typing import Optional

from backend.strategies.btc_amplitude import (  # reuse shared types
    AmplitudeLevel,
    AmplitudeTrade,
    Candle,
)


# ---------------------------------------------------------------------------
# ETH amplitude level definitions
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Original parameters (kept for reference)
# ---------------------------------------------------------------------------
# ETH_AMPLITUDE_LEVELS_ORIGINAL: list[AmplitudeLevel] = [
#     AmplitudeLevel(
#         key="micro", name="微幅",
#         amplitude=8.0, confirm=2.0, target=4.0, leverage=15, stop_loss_pct=6.0,
#         invest_ratio=0.25,
#         daily_amp_threshold=None, hourly_amp_threshold=None,
#     ),
#     AmplitudeLevel(
#         key="small", name="小幅",
#         amplitude=12.0, confirm=4.0, target=3.5, leverage=12, stop_loss_pct=8.0,
#         invest_ratio=0.2,
#         daily_amp_threshold=None, hourly_amp_threshold=None,
#         hourly_count_threshold={"count": 3, "amp": 3.0},
#     ),
#     AmplitudeLevel(
#         key="medium", name="中幅",
#         amplitude=18.0, confirm=6.0, target=1.5, leverage=10, stop_loss_pct=12.0,
#         invest_ratio=0.2,
#         daily_amp_threshold=None, hourly_amp_threshold=6.0,
#     ),
#     AmplitudeLevel(
#         key="large", name="大幅",
#         amplitude=25.0, confirm=10.0, target=15.0, leverage=8, stop_loss_pct=15.0,
#         invest_ratio=0.2,
#         daily_amp_threshold=15.0, hourly_amp_threshold=None,
#     ),
#     AmplitudeLevel(
#         key="huge", name="巨幅",
#         amplitude=35.0, confirm=15.0, target=22.0, leverage=5, stop_loss_pct=22.0,
#         invest_ratio=0.2,
#         daily_amp_threshold=None, hourly_amp_threshold=None,
#     ),
# ]

# ---------------------------------------------------------------------------
# Optimized parameters (grid search rank #2)
# consolidation=1.5%, cooling=20h → WinRate 79%, MaxDD 47%, Return 26004%
# ---------------------------------------------------------------------------
ETH_AMPLITUDE_LEVELS: list[AmplitudeLevel] = [
    AmplitudeLevel(
        key="micro", name="微幅",
        amplitude=8.0, confirm=2.0, target=6.0, leverage=18, stop_loss_pct=6.0,
        invest_ratio=0.25,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="small", name="小幅",
        amplitude=12.0, confirm=3.0, target=5.0, leverage=12, stop_loss_pct=6.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
        hourly_count_threshold={"count": 3, "amp": 3.0},
    ),
    AmplitudeLevel(
        key="medium", name="中幅",
        amplitude=18.0, confirm=6.0, target=1.5, leverage=10, stop_loss_pct=12.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=6.0,
    ),
    AmplitudeLevel(
        key="large", name="大幅",
        amplitude=25.0, confirm=10.0, target=15.0, leverage=8, stop_loss_pct=15.0,
        invest_ratio=0.2,
        daily_amp_threshold=15.0, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="huge", name="巨幅",
        amplitude=35.0, confirm=15.0, target=22.0, leverage=5, stop_loss_pct=22.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
]


# ---------------------------------------------------------------------------
# Strategy
# ---------------------------------------------------------------------------

class ETHAmplitudeStrategy:
    """ETH Amplitude Predictor — weekly model strategy logic.

    The engine feeds candle data in; this class decides what to do.
    Key difference from BTC: level is determined by querying the previous
    7-day amplitude, not by detecting a real-time swing completion.
    """

    def __init__(
        self,
        amplitude_levels: Optional[list[AmplitudeLevel]] = None,
        cooling_period_hours: int = 10,
        consolidation_hours: int = 4,
        consolidation_threshold: float = 1.5,   # ETH: slightly looser than BTC's 1.3%
        cycle_days: int = 15,
        weekly_lookback_days: int = 7,
    ):
        # Sort levels by amplitude descending (largest first, for matching)
        self.levels: list[AmplitudeLevel] = sorted(
            amplitude_levels or ETH_AMPLITUDE_LEVELS,
            key=lambda x: x.amplitude,
            reverse=True,
        )
        self.level_map: dict[str, AmplitudeLevel] = {lv.key: lv for lv in self.levels}

        self.cooling_period_hours = cooling_period_hours
        self.consolidation_hours = consolidation_hours
        self.consolidation_threshold = consolidation_threshold
        self.cycle_days = cycle_days
        self.weekly_lookback_days = weekly_lookback_days

    # ------------------------------------------------------------------
    # Weekly level determination (ETH-specific)
    # ------------------------------------------------------------------

    def determine_weekly_level(
        self,
        weekly_high: float,
        weekly_low: float,
    ) -> Optional[str]:
        """Determine amplitude level from previous 7-day high/low.

        Returns the level key (e.g. 'micro', 'small', ...) or None if
        the weekly amplitude is below all level thresholds.
        """
        if weekly_low <= 0:
            return "micro"  # fallback — matches standalone script behaviour
        weekly_amp = (weekly_high - weekly_low) / weekly_low * 100

        # Match the highest level whose amplitude threshold is met.
        # self.levels is already sorted largest-first, so the first match
        # is the highest qualifying level.
        for lv in self.levels:
            if weekly_amp >= lv.amplitude:
                return lv.key

        # Amplitude below all thresholds — use smallest level (micro) as fallback.
        # This matches the standalone script's behaviour: always return a valid level.
        return "micro"

    # ------------------------------------------------------------------
    # Consolidation check (same logic as BTC, different threshold)
    # ------------------------------------------------------------------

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
    # Entry / exit helpers (identical to BTC strategy)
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
    # 5m / 1h TP/SL priority logic (identical to BTC strategy)
    # ------------------------------------------------------------------

    @staticmethod
    def resolve_5m_priority(
        candles_5m: list[Candle],
        tp_price: float,
        sl_price: float,
        direction: str,
    ) -> tuple[Optional[str], Optional[object]]:
        """Scan 5m candles to find which of TP/SL triggers first.

        Returns ('target'|'stop_loss'|None, exit_time|None).
        """
        from datetime import datetime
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
    ) -> tuple[Optional[str], Optional[int], Optional[object]]:
        """Scan 1h candles to find first TP/SL hour.

        Returns ('target'|'stop_loss'|'same_hour'|None, candle_index|None, candle_time|None).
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
