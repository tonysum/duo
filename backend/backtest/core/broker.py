"""Broker — abstract order matching / TP-SL checking layer."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .bar import Bar
    from .order import Order, Trade


@dataclass
class FillResult:
    """Outcome of a broker.try_fill() call."""

    filled:     bool
    fill_price: float = 0.0
    fill_time:  datetime | None = None
    commission: float = 0.0
    slippage:   float = 0.0


class Broker(ABC):
    """Abstract order matching and TP/SL monitoring.

    The engine calls:
      1. ``check_exits(open_trades, bar)`` at bar open to catch TP/SL.
      2. ``try_fill(order, bar, next_bar)`` for new orders.

    Built-in implementations
    ------------------------
    - **BarBroker** — fills market orders at next-bar open. Simple, fast.
    - **OHLCBroker** — uses bar high/low to check TP/SL intra-bar.
    - **FiveMinBroker** — drills into 5m data for precision (crypto).
    """

    @abstractmethod
    def try_fill(
        self,
        order:    "Order",
        bar:      "Bar",
        next_bar: "Bar | None",
    ) -> FillResult:
        """Attempt to fill *order* using current/next bar information.

        Parameters
        ----------
        order:
            The order signal emitted by the strategy.
        bar:
            The bar on which on_bar() was called (signal bar).
        next_bar:
            The immediately following bar; None if last bar in series.
            Market orders typically fill at next_bar.open.

        Returns
        -------
        FillResult with filled=True if the order was executed.
        """
        ...

    @abstractmethod
    def check_exits(
        self,
        open_trades: list["Trade"],
        bar:         "Bar",
    ) -> list[tuple["Trade", str, float]]:
        """Check whether any open trade's TP or SL was hit this bar.

        Returns
        -------
        List of (trade, exit_reason, exit_price) tuples.
        exit_reason is one of: "tp", "sl".
        """
        ...
