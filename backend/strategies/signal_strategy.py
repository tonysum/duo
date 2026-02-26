"""Signal-driven strategy abstract base class.

Separates strategy logic (entry/exit decisions, dynamic TP, state transitions)
from engine logic (data access, position execution, capital management, reporting).

The engine provides an EngineContext for data access; the strategy makes decisions.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Optional


@dataclass
class EntryDecision:
    """Result of a should_enter() call."""
    accept: bool
    reason: str = ""
    metrics: Optional[dict] = None


@dataclass
class ExitDecision:
    """Result of a check_exit() call."""
    price: Decimal
    time: datetime
    reason: str


@dataclass
class EngineContext:
    """Data access interface provided by the engine to the strategy.

    The strategy should NOT access the database directly; it uses
    these callbacks to fetch prices and candle data.
    """
    get_price_1h: Callable[[str, datetime], Optional[Decimal]]
    get_price_5m: Callable[[str, datetime], Optional[Decimal]]
    get_5m_candles: Callable[[str, datetime, datetime], list]
    calc_5m_drop_ratio: Callable[[str, datetime, datetime, Decimal, float], Optional[float]]
    risk_filters: Any  # RiskFilters | None
    config: Any  # SurgeShortEngineConfig


class SignalStrategy(ABC):
    """Abstract base class for signal-driven trading strategies.

    Engine responsibilities (NOT in strategy):
      - Date/hour loop, signal scanning
      - Position execution (capital deduction, margin)
      - Position sizing
      - Portfolio/equity tracking
      - Report generation

    Strategy responsibilities (IN strategy):
      - Entry filtering (should_enter)
      - Exit determination (check_exit)
      - Position state updates (update_position) — dynamic TP, strength eval
      - Position object creation (create_position)
    """

    @abstractmethod
    def should_enter(
        self,
        signal: Any,
        entry_price: Decimal,
        entry_time: datetime,
        signal_price: Decimal,
        context: EngineContext,
    ) -> EntryDecision:
        """Decide whether to enter a trade.

        Args:
            signal: The scanner signal (ScannerSignal).
            entry_price: Resolved entry price.
            entry_time: Resolved entry time.
            signal_price: Original signal price.
            context: Engine context with data access and config.

        Returns:
            EntryDecision with accept=True/False and reason.
        """

    @abstractmethod
    def check_exit(
        self,
        position: Any,
        candle_data: tuple,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check if a position should exit based on a single 5m candle.

        Called for each 5m candle within the scan window.

        Args:
            position: Current position state.
            candle_data: (open, high, low, close) as Decimals.
            candle_time: Timestamp of the candle.
            hold_hours: Hours since entry.
            context: Engine context.

        Returns:
            ExitDecision if position should close, None otherwise.
        """

    @abstractmethod
    def check_hourly_exit(
        self,
        position: Any,
        current_price: Decimal,
        current_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> Optional[ExitDecision]:
        """Check hourly-level exit conditions (early stops, max hold, 24h weak, etc.).

        Called once per hour after all 5m candles have been processed.

        Args:
            position: Current position state.
            current_price: Best available price at current hour.
            current_time: Current hour timestamp.
            hold_hours: Hours since entry.
            context: Engine context.

        Returns:
            ExitDecision if position should close, None otherwise.
        """

    @abstractmethod
    def update_position(
        self,
        position: Any,
        candle_time: datetime,
        hold_hours: float,
        context: EngineContext,
    ) -> None:
        """Update position state: dynamic TP evaluation, strength changes.

        Called for each 5m candle. Modifies position in-place.
        """

    @abstractmethod
    def create_position(
        self,
        signal: Any,
        entry_price: Decimal,
        entry_time: datetime,
        signal_price: Decimal,
        size: Decimal,
        margin: Decimal,
        leverage: int,
    ) -> Any:
        """Create and return a position state object (PositionState or PositionStateV2)."""

    @abstractmethod
    def get_config_display(self) -> dict[str, str]:
        """Return strategy parameters for display in reports/CLI."""
