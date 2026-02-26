"""HM1L signal strategy — consecutive 2-hour sell-volume-surge short.

Extracted from hm1l.py (BuySurgeBacktest). Key differences from SurgeShortSignalStrategy:
  - Consecutive 2-hour surge confirmation (strategy tracks previous hour signals)
  - Entry gain filter: reject if gain outside [-3%, +1.6%]
  - Dynamic TP: 2h eval (5.5% drop threshold, 60% ratio), 12h eval (7.5%, 60%)
  - 12h early stop at 3.7% (enabled), 2h early stop disabled
  - No observing / virtual tracking (disabled)
  - Config: 3x leverage, 10% position, 10 max positions

Engine-side responsibilities (NOT here):
  - Data fetching, position sizing, capital mgmt, reporting
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

from backend.core.models import PositionSide
from backend.scanners.surge import SurgeSignal as ScannerSignal
from backend.strategies.signal_strategy import (
    SignalStrategy,
    EntryDecision,
    ExitDecision,
    EngineContext,
)

# Import position state class from engine
from backend.backtest.surge_short_engine import PositionStateV2


class HM1LSignalStrategy(SignalStrategy):
    """HM1L strategy: sell-volume-surge short with entry gain filter.

    Matches hm1l.py behavior: single-hour surge signal + entry gain filter.
    """

    def __init__(self):
        # Entry gain filter bounds (percentage)
        self.entry_gain_min = -3.0
        self.entry_gain_max = 1.6

    # ------------------------------------------------------------------
    # Entry Decision
    # ------------------------------------------------------------------

    def should_enter(
        self,
        signal: ScannerSignal,
        entry_price: Decimal,
        entry_time: datetime,
        signal_price: Decimal,
        context: EngineContext,
    ) -> EntryDecision:
        """Check entry gain filter (hm1l-specific)."""

        # --- Entry gain filter ---
        if signal_price > 0:
            entry_gain_pct = float((entry_price - signal_price) / signal_price * 100)
        else:
            entry_gain_pct = 0.0

        if entry_gain_pct < self.entry_gain_min or entry_gain_pct > self.entry_gain_max:
            return EntryDecision(
                accept=False,
                reason=f"entry_gain_out_of_range ({entry_gain_pct:.2f}% not in [{self.entry_gain_min}, {self.entry_gain_max}])",
            )

        return EntryDecision(accept=True, metrics={"entry_gain_pct": entry_gain_pct})

    # ------------------------------------------------------------------
    # Position Creation
    # ------------------------------------------------------------------

    def create_position(
        self,
        signal: ScannerSignal,
        entry_price: Decimal,
        entry_time: datetime,
        signal_price: Decimal,
        size: Decimal,
        margin: Decimal,
        leverage: int,
    ) -> PositionStateV2:
        """Create a V2 position (HM1L always uses V2 features)."""
        return PositionStateV2(
            symbol=signal.symbol,
            side=PositionSide.SHORT,
            entry_price=entry_price,
            entry_time=entry_time,
            size=size,
            margin=margin,
            leverage=leverage,
            signal=signal,
            signal_price=signal_price,
            signal_time=signal.signal_date,
            tp_pct=33.0,  # strong — will be overridden by engine config
            max_price=entry_price,
            min_price=entry_price,
        )

    # ------------------------------------------------------------------
    # 5m Candle-Level Exit (SL / TP)
    # ------------------------------------------------------------------

    def check_exit(
        self,
        position: PositionStateV2,
        candle_data: tuple,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check SL/TP on each 5m candle."""
        c_open, c_high, c_low, c_close = candle_data
        config = context.config

        # Stop loss (price UP for SHORT)
        sl_price = position.stop_loss_price(config.stop_loss_pct)
        if c_high >= sl_price:
            exec_price = max(sl_price, c_open)
            return ExitDecision(price=exec_price, time=candle_time, reason="stop_loss")

        # Take profit (price DOWN for SHORT)
        tp_price = position.take_profit_price()
        if c_low <= tp_price:
            exec_price = min(tp_price, c_open)
            return ExitDecision(price=exec_price, time=candle_time, reason="take_profit")

        return None

    # ------------------------------------------------------------------
    # Hourly-Level Exit (early stops, max hold)
    # ------------------------------------------------------------------

    def check_hourly_exit(
        self,
        position: PositionStateV2,
        current_price: Decimal,
        current_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check 12h early stop and 72h max hold."""
        config = context.config

        # --- Max hold time (72h) ---
        if hold_hours >= config.max_hold_hours:
            return ExitDecision(
                price=current_price, time=current_time, reason="max_hold_time"
            )

        # --- 12h early stop ---
        if (
            config.enable_12h_early_stop
            and not getattr(position, "checked_12h_early_stop", True)
            and hold_hours >= 12.0
        ):
            position.checked_12h_early_stop = True
            price_12h = context.get_price_5m(
                position.symbol, position.entry_time + timedelta(hours=12)
            )
            if price_12h is not None:
                change = (price_12h - position.entry_price) / position.entry_price
                if change > Decimal(str(config.early_stop_12h_threshold)):
                    return ExitDecision(
                        price=price_12h,
                        time=position.entry_time + timedelta(hours=12),
                        reason="early_stop_loss_12h",
                    )

        return None

    # ------------------------------------------------------------------
    # Dynamic TP Update
    # ------------------------------------------------------------------

    def update_position(
        self,
        position: PositionStateV2,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> None:
        """Update dynamic TP at 2h and 12h checkpoints.

        HM1L logic:
          - 0–2h: always strong (config.strong_tp_pct)
          - 2h eval: 5m drop ratio ≥ 60% with 5.5% threshold → strong, else → medium
          - 12h eval: 5m drop ratio ≥ 60% with 7.5% threshold → strong, else → weak
        """
        config = context.config

        if hold_hours < 2.0:
            return  # Always strong in first 2 hours

        # 2h evaluation (run once)
        if not position.evaluated_2h and hold_hours >= 2.0:
            position.evaluated_2h = True
            pct_drop = context.calc_5m_drop_ratio(
                position.symbol,
                position.entry_time,
                position.entry_time + timedelta(hours=2),
                position.entry_price,
                config.strength_eval_2h_growth,
            )
            if pct_drop is not None and pct_drop >= config.strength_eval_2h_ratio:
                position.tp_pct = config.strong_tp_pct
                position.strength_2h = "strong"
            else:
                position.tp_pct = config.medium_tp_pct
                position.strength = "medium"
                position.strength_2h = "medium"

        # 12h evaluation (run once)
        if not position.evaluated_12h and hold_hours >= 12.0:
            position.evaluated_12h = True
            pct_drop = context.calc_5m_drop_ratio(
                position.symbol,
                position.entry_time,
                position.entry_time + timedelta(hours=12),
                position.entry_price,
                config.strength_eval_12h_growth,
            )
            if pct_drop is not None and pct_drop >= config.strength_eval_12h_ratio:
                position.tp_pct = config.strong_tp_pct
                position.strength = "strong"
                position.strength_12h = "strong"
            else:
                # Check consecutive surge: if both signal+entry hour had surge,
                # keep 2h evaluation level (matches hm1l.py behavior)
                if getattr(position, "is_consecutive_surge", False):
                    # Keep current TP from 2h evaluation (strong or medium)
                    position.strength_12h = position.strength_2h + "_consecutive"
                else:
                    position.tp_pct = config.weak_tp_pct
                    position.strength = "weak"
                    position.strength_12h = "weak"

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def get_config_display(self) -> dict[str, str]:
        return {
            "strategy": "hm1l",
            "entry_gain_filter": f"[{self.entry_gain_min}%, {self.entry_gain_max}%]",
            "consecutive_2h": "enabled",
        }
