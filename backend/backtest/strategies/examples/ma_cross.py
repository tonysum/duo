"""Example strategy: simple MA crossover.

This file serves as a minimal template showing how to implement
the Strategy interface. Copy and modify to create your own strategy.

Usage
-----
::

    from backend.backtest.strategies.examples.ma_cross import MACrossStrategy
    from backend.backtest.core import BacktestEngine, Account
    from backend.backtest.feeds import PostgresDataFeed
    from backend.backtest.brokers import OHLCBroker
    from datetime import datetime, timezone

    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    end   = datetime(2026, 1, 1, tzinfo=timezone.utc)

    engine = BacktestEngine(
        feed     = PostgresDataFeed(),
        strategy = MACrossStrategy(fast=10, slow=50),
        broker   = OHLCBroker(),
        account  = Account(initial_capital=10_000),
    )
    result = engine.run("ETHUSDT", start, end)
    print(result.summary())
"""
from __future__ import annotations

from collections import deque

from backend.backtest.core.bar import Bar
from backend.backtest.core.account import AccountView
from backend.backtest.core.order import Order
from backend.backtest.core.strategy import Strategy, BacktestContext


class MACrossStrategy(Strategy):
    """Golden/death cross strategy using simple moving averages.

    Entry rules
    -----------
    - **Long entry**: fast MA crosses above slow MA, no current position.
    - **Exit**: fast MA crosses below slow MA (sends closing market order).

    Parameters
    ----------
    fast:
        Period of the fast moving average (default 10).
    slow:
        Period of the slow moving average (default 50).
    size_pct:
        Fraction of available cash to commit per trade (default 0.95).
    stop_loss_pct:
        Stop-loss distance from entry as a fraction (default 0.05 = 5%).
    """

    def __init__(
        self,
        fast: int       = 10,
        slow: int       = 50,
        size_pct: float = 0.95,
        stop_loss_pct: float = 0.05,
    ) -> None:
        self.fast_period   = fast
        self.slow_period   = slow
        self.size_pct      = size_pct
        self.stop_loss_pct = stop_loss_pct

        self._closes: deque[float] = deque(maxlen=slow)
        self._prev_fast_above: bool | None = None

    # ------------------------------------------------------------------
    # Strategy interface
    # ------------------------------------------------------------------

    def on_start(self, context: BacktestContext) -> None:
        self._closes.clear()
        self._prev_fast_above = None

    def on_bar(self, bar: Bar, account: AccountView) -> list[Order]:
        self._closes.append(bar.close)

        if len(self._closes) < self.slow_period:
            return []   # not enough data yet

        closes = list(self._closes)
        fast_ma = sum(closes[-self.fast_period:]) / self.fast_period
        slow_ma = sum(closes) / self.slow_period
        fast_above = fast_ma > slow_ma

        orders: list[Order] = []
        position = account.position(bar.symbol)

        if self._prev_fast_above is not None:
            if fast_above and not self._prev_fast_above:
                # Golden cross → open long (if not already in)
                if position is None:
                    sl_price = bar.close * (1 - self.stop_loss_pct)
                    orders.append(Order(
                        symbol    = bar.symbol,
                        side      = "long",
                        size_pct  = self.size_pct,
                        stop_loss = sl_price,
                        tag       = f"ma_cross_long fast={self.fast_period} slow={self.slow_period}",
                    ))
            elif not fast_above and self._prev_fast_above:
                # Death cross → close existing long
                if position is not None and position.side == "long":
                    orders.append(Order(
                        symbol   = bar.symbol,
                        side     = "short",   # close signal (engine closes the open trade)
                        size_pct = 1.0,
                        tag      = "ma_cross_exit",
                    ))

        self._prev_fast_above = fast_above
        return orders

    # ------------------------------------------------------------------
    # Optimisation support
    # ------------------------------------------------------------------

    @classmethod
    def param_space(cls) -> dict[str, list]:
        return {
            "fast":          [5, 10, 20],
            "slow":          [30, 50, 100],
            "stop_loss_pct": [0.03, 0.05, 0.08],
        }
