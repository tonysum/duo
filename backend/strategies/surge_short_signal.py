"""Surge Short signal strategy — V1/V2 unified implementation.

Extracted from surge_short_engine.py. Contains all trading decision logic:
  - Entry filtering (risk filters, entry gain checks)
  - Exit conditions (SL, TP, early stops, max hold, observing, virtual)
  - Dynamic take-profit evaluation (strength at 2h/12h)
  - Position state creation

Engine-side responsibilities (NOT here):
  - Data fetching (prices, candles)
  - Position execution (capital, margin)
  - Signal scanning
  - Reporting
"""

from dataclasses import dataclass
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
from backend.backtest.surge_short_engine import CoinStrength, PositionStatus

# Import position state classes from engine (they stay in the engine module)
from backend.backtest.surge_short_engine import PositionState, PositionStateV2


class SurgeShortSignalStrategy(SignalStrategy):
    """Surge short strategy for signal-driven backtest.

    Supports both V1 and V2 modes by delegating to mode-specific helpers.
    All logic faithfully extracted from SurgeShortEngine methods.
    """

    def __init__(self, mode: str = "v2"):
        self.mode = mode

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
        """Decide whether to enter. Applies risk filters (V2 only)."""
        config = context.config

        # Entry gain metric (for info only at this stage)
        if signal_price > 0:
            entry_gain_pct = float((entry_price - signal_price) / signal_price * 100)
        else:
            entry_gain_pct = 0.0

        # Risk filters (V2 only)
        if self.mode == "v2" and context.risk_filters:
            result = context.risk_filters.check_all(
                symbol=signal.symbol,
                entry_datetime=entry_time,
                entry_price=entry_price,
                signal_price=signal_price,
            )
            if not result.should_trade:
                return EntryDecision(
                    accept=False,
                    reason=result.reason,
                    metrics=result.metrics,
                )

        return EntryDecision(accept=True)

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
    ) -> PositionState | PositionStateV2:
        """Create the appropriate position state object."""
        if self.mode == "v2":
            from backend.backtest.surge_short_engine import SurgeShortEngineConfig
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
                tp_pct=33.0,  # Will be overridden by engine with config.strong_tp_pct
                max_price=entry_price,
                min_price=entry_price,
            )
        else:
            return PositionState(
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
                tp_pct=Decimal("0.33"),  # Will be overridden by engine
                max_price=entry_price,
                min_price=entry_price,
            )

    # ------------------------------------------------------------------
    # 5m Candle-Level Exit Check (SL / TP / Observing)
    # ------------------------------------------------------------------

    def check_exit(
        self,
        position: PositionState | PositionStateV2,
        candle_data: tuple,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check SL/TP on a single 5m candle. Also handles observing exits."""
        c_open, c_high, c_low, c_close = candle_data
        config = context.config

        # ----- Observing state (V2 only) -----
        if (
            self.mode == "v2"
            and hasattr(position, "status")
            and position.status == PositionStatus.OBSERVING
        ):
            return self._check_observing_exit(
                position, c_close, candle_time, hold_hours, config
            )

        # ----- Stop loss (price UP for SHORT) -----
        sl_price = position.stop_loss_price(config.stop_loss_pct)
        if c_high >= sl_price:
            exec_price = max(sl_price, c_open)
            return ExitDecision(price=exec_price, time=candle_time, reason="stop_loss")

        # ----- Take profit (price DOWN for SHORT) -----
        tp_price = position.take_profit_price()
        if c_low <= tp_price:
            exec_price = min(tp_price, c_open)
            return ExitDecision(price=exec_price, time=candle_time, reason="take_profit")

        return None

    # ------------------------------------------------------------------
    # Hourly-Level Exit Check (early stops, max hold, 24h weak, etc.)
    # ------------------------------------------------------------------

    def check_hourly_exit(
        self,
        position: PositionState | PositionStateV2,
        current_price: Decimal,
        current_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check hourly exit conditions after all 5m candles are processed."""
        config = context.config

        # ----- 24h weak-exit → transition to OBSERVING (V2) -----
        if (
            self.mode == "v2"
            and hasattr(position, "status")
            and position.status == PositionStatus.NORMAL
            and config.enable_weak_24h_exit
            and 24 <= hold_hours < 25
        ):
            return_24h = (current_price - position.entry_price) / position.entry_price
            if return_24h < Decimal(str(config.weak_24h_threshold)):
                # Transition to OBSERVING — return a special sentinel
                position.status = PositionStatus.OBSERVING
                position.observing_since = current_time
                position.observing_entry_price = position.entry_price
                position.weak_24h_pnl = (
                    (current_price - position.entry_price)
                    / position.entry_price
                    * config.leverage
                    * position.margin
                )
                # Signal to engine that capital should be returned
                return ExitDecision(
                    price=current_price,
                    time=current_time,
                    reason="_transition_observing",  # Engine-internal: not a real close
                )

        # ----- Max hold time -----
        if hold_hours >= config.max_hold_hours:
            return ExitDecision(
                price=current_price, time=current_time, reason="max_hold_time"
            )

        # ----- 2h early stop (V2) -----
        if (
            self.mode == "v2"
            and config.enable_2h_early_stop
            and not getattr(position, "checked_2h_early_stop", True)
            and hold_hours >= 2.0
        ):
            position.checked_2h_early_stop = True
            price_5m = context.get_price_5m(
                position.symbol, position.entry_time + timedelta(hours=2)
            )
            if price_5m is not None:
                change = (price_5m - position.entry_price) / position.entry_price
                if change > Decimal(str(config.early_stop_2h_threshold)):
                    return ExitDecision(
                        price=price_5m,
                        time=position.entry_time + timedelta(hours=2),
                        reason="early_stop_loss",
                    )

        # ----- 12h early stop (V2) -----
        if (
            self.mode == "v2"
            and config.enable_12h_early_stop
            and not getattr(position, "checked_12h_early_stop", True)
            and hold_hours >= 12.0
        ):
            position.checked_12h_early_stop = True
            price_5m = context.get_price_5m(
                position.symbol, position.entry_time + timedelta(hours=12)
            )
            if price_5m is not None:
                change = (price_5m - position.entry_price) / position.entry_price
                if change > Decimal(str(config.early_stop_12h_threshold)):
                    return ExitDecision(
                        price=price_5m,
                        time=position.entry_time + timedelta(hours=12),
                        reason="early_stop_loss_12h",
                    )

        # ----- 24h max-gain exit (V2) -----
        if (
            self.mode == "v2"
            and config.enable_max_gain_24h_exit
            and 24 <= hold_hours < 25
            and getattr(position, "status", None) == PositionStatus.NORMAL
        ):
            gain = (current_price - position.entry_price) / position.entry_price
            if gain > Decimal(str(config.max_gain_24h_threshold)):
                return ExitDecision(
                    price=current_price,
                    time=current_time,
                    reason="max_gain_24h_exit",
                )

        return None

    # ------------------------------------------------------------------
    # Dynamic TP Update (strength evaluation at 2h/12h)
    # ------------------------------------------------------------------

    def update_position(
        self,
        position: PositionState | PositionStateV2,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> None:
        """Update dynamic TP based on coin strength evaluation."""
        if self.mode == "v2":
            self._update_dynamic_tp_v2(position, candle_time, hold_hours, context)
        else:
            self._update_dynamic_tp_v1(position, candle_time, hold_hours, context)

    def _update_dynamic_tp_v1(self, pos, current_time, hold_hours, context):
        """V1 dynamic TP: simple price-based evaluation at 2h and 12h."""
        config = context.config
        # 2h evaluation
        if hold_hours >= 2 and not pos.evaluated_2h:
            pos.evaluated_2h = True
            price_change = (pos.min_price - pos.entry_price) / pos.entry_price
            if price_change > Decimal("-0.015"):
                pos.strength = "medium"
                pos.tp_pct = Decimal(str(config.medium_tp_pct / 100))
        # 12h evaluation
        if hold_hours >= 12 and not pos.evaluated_12h:
            pos.evaluated_12h = True
            current_price = context.get_price_1h(pos.symbol, current_time)
            if current_price:
                price_change = (current_price - pos.entry_price) / pos.entry_price
                if price_change > Decimal("0.025"):
                    pos.strength = "weak"
                    pos.tp_pct = Decimal(str(config.weak_tp_pct / 100))

    def _update_dynamic_tp_v2(self, pos, current_time, hold_hours, context):
        """V2 dynamic TP: uses 5m drop ratio for strength evaluation."""
        config = context.config
        # 0–2h: always strong
        if hold_hours < 2.0:
            return
        # 2h evaluation (run once)
        if not pos.evaluated_2h and hold_hours >= 2.0:
            pos.evaluated_2h = True
            pct_drop = context.calc_5m_drop_ratio(
                pos.symbol,
                pos.entry_time,
                pos.entry_time + timedelta(hours=2),
                pos.entry_price,
                config.strength_eval_2h_growth,
            )
            if pct_drop is not None and pct_drop >= config.strength_eval_2h_ratio:
                pos.strength = CoinStrength.STRONG
                pos.tp_pct = config.strong_tp_pct
            else:
                pos.strength = CoinStrength.MEDIUM
                pos.tp_pct = config.medium_tp_pct
        # 12h evaluation (run once)
        if not pos.evaluated_12h and hold_hours >= 12.0:
            pos.evaluated_12h = True
            pct_drop = context.calc_5m_drop_ratio(
                pos.symbol,
                pos.entry_time,
                pos.entry_time + timedelta(hours=12),
                pos.entry_price,
                config.strength_eval_12h_growth,
            )
            if pct_drop is not None and pct_drop >= config.strength_eval_12h_ratio:
                pos.strength = CoinStrength.STRONG
                pos.tp_pct = config.strong_tp_pct
            else:
                pos.strength = CoinStrength.WEAK
                pos.tp_pct = config.weak_tp_pct

    # ------------------------------------------------------------------
    # Observing Mode Helper
    # ------------------------------------------------------------------

    def _check_observing_exit(
        self,
        pos: PositionStateV2,
        current_price: Decimal,
        current_time: datetime,
        total_hold_hours: float,
        config: Any,
    ) -> Optional[ExitDecision]:
        """Handle observing state: virtual tracking, timeout, TP."""
        if pos.observing_entry_price is None:
            pos.observing_entry_price = pos.entry_price

        price_change = (current_price - pos.observing_entry_price) / pos.observing_entry_price
        lev_return = price_change * config.leverage

        # Total hold timeout
        if total_hold_hours >= config.max_hold_hours:
            return ExitDecision(
                price=current_price, time=current_time, reason="observing_timeout"
            )

        # Path A: drops -18% → transition to virtual tracking
        if lev_return <= Decimal("-0.18"):
            pos.status = PositionStatus.VIRTUAL_TRACKING
            pos.is_virtual_tracking = True
            pos.virtual_entry_price = current_price
            return ExitDecision(
                price=current_price,
                time=current_time,
                reason="_transition_virtual",  # Engine-internal sentinel
            )

        # Path B: gains +11% → take profit
        if lev_return >= Decimal("0.11"):
            return ExitDecision(
                price=current_price,
                time=current_time,
                reason="observing_take_profit",
            )

        # Path C: observing timeout
        if pos.observing_since:
            obs_hours = (current_time - pos.observing_since).total_seconds() / 3600
            if obs_hours >= config.max_hold_hours:
                return ExitDecision(
                    price=current_price,
                    time=current_time,
                    reason="observing_timeout",
                )

        return None  # Keep observing

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def get_config_display(self) -> dict[str, str]:
        return {"mode": self.mode, "strategy": "surge_short"}
