"""BacktestEngine — time-series orchestrator."""
from __future__ import annotations

import time
from datetime import datetime

from .account import Account
from .bar import Bar
from .broker import Broker
from .feed import DataFeed
from .order import Order, Trade
from .result import RunResult
from .strategy import BacktestContext, Strategy


class BacktestEngine:
    """Drive a Strategy through historical bars.

    The engine is responsible for:
      1. Loading bars from DataFeed.
      2. At each bar:
         a. Ask Broker to check TP/SL for open trades.
         b. Call Strategy.on_bar() → list of Orders.
         c. For each Order, ask Broker to fill.
      3. After the last bar, settle any remaining open trades at close.
      4. Compute summary statistics and return RunResult.

    Example
    -------
    ::

        from backend.backtest.core import BacktestEngine
        from backend.backtest.feeds import PostgresDataFeed
        from backend.backtest.brokers import OHLCBroker
        from my_strategies import MACrossStrategy

        engine = BacktestEngine(
            feed     = PostgresDataFeed(),
            strategy = MACrossStrategy(fast=10, slow=50),
            broker   = OHLCBroker(),
            account  = Account(initial_capital=10_000),
        )
        result = engine.run("ETHUSDT", start, end)
        print(result.summary())
    """

    def __init__(
        self,
        feed:      DataFeed,
        strategy:  Strategy,
        broker:    Broker,
        account:   Account,
        timeframe: str = "1h",
    ) -> None:
        self._feed      = feed
        self._strategy  = strategy
        self._broker    = broker
        self._account   = account
        self._timeframe = timeframe

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(
        self,
        symbol: str,
        start:  datetime,
        end:    datetime,
    ) -> RunResult:
        """Run a single-symbol backtest and return a RunResult."""
        t0   = time.perf_counter()
        bars = self._feed.load(symbol, start, end, self._timeframe)
        if not bars:
            return RunResult(
                symbol=symbol,
                timeframe=self._timeframe,
                strategy_name=self._strategy.name,
                initial_capital=self._account.initial_capital,
                final_capital=self._account.initial_capital,
                error=f"No data for {symbol} [{start.date()} → {end.date()}]",
            )

        ctx = BacktestContext(
            symbol=symbol, timeframe=self._timeframe,
            start=start, end=end,
            params=self._strategy.param_space(),
        )
        self._strategy.on_start(ctx)

        for i, bar in enumerate(bars):
            next_bar: Bar | None = bars[i + 1] if i + 1 < len(bars) else None

            # 1. Check TP / SL for existing open positions
            exits = self._broker.check_exits(self._account.open_trades, bar)
            for trade, reason, exit_price in exits:
                self._account.close_position(trade, bar.timestamp, exit_price, reason)
                self._strategy.on_trade_closed(trade)

            # 2. Strategy signal — state machine runs freely, like v2 Pass 1
            account_view = self._account.snapshot()
            orders: list[Order] = self._strategy.on_bar(bar, account_view) or []


            for order in orders:
                order_symbol = order.symbol or symbol

                # Single-position check: if a position is already open for this symbol,
                # cancel the order — equivalent to v2 Pass-2 single-position enforcement.
                if self._account.has_position(order_symbol):
                    cancelled = Trade(
                        symbol      = order_symbol,
                        side        = order.side,
                        entry_time  = bar.timestamp,
                        entry_price = order.price or bar.close,
                        size        = 0.0,
                        invest      = 0.0,
                        leverage    = order.leverage,
                        take_profit = order.take_profit,
                        stop_loss   = order.stop_loss,
                        tag         = order.tag,
                        status      = "cancelled",
                        exit_reason = "cancelled",
                        exit_time   = bar.timestamp,
                        exit_price  = order.price or bar.close,
                        pnl         = 0.0,
                        pnl_pct     = 0.0,
                    )
                    self._account._closed_trades.append(cancelled)  # noqa: SLF001
                    continue

                fill = self._broker.try_fill(order, bar, next_bar)
                if fill.filled:
                    # Calculate invest from total equity (cash + locked margin) and order's size_pct.
                    # Using equity rather than cash ensures correct sizing even when cash is
                    # temporarily low (e.g. multi-symbol portfolio with capital tied up).
                    size_pct = order.size_pct if order.size_pct else 1.0
                    invest   = self._account.equity * size_pct
                    size     = invest / fill.fill_price if fill.fill_price else 0.0
                    trade = Trade(
                        symbol      = order_symbol,
                        side        = order.side,
                        entry_time  = fill.fill_time or bar.timestamp,
                        entry_price = fill.fill_price,
                        size        = size,
                        invest      = invest,
                        leverage    = order.leverage,
                        take_profit = order.take_profit,
                        stop_loss   = order.stop_loss,
                        tag         = order.tag,
                    )
                    self._account.open_position(trade)

            # 4. Record equity at bar close
            self._account.record_equity(bar.timestamp, bar.close)

        # End-of-backtest: close remaining open positions at last bar close
        if bars:
            last_bar = bars[-1]
            for trade in list(self._account.open_trades):
                self._account.close_position(
                    trade, last_bar.timestamp, last_bar.close, "eob"
                )
                self._strategy.on_trade_closed(trade)

        self._strategy.on_end(ctx)

        result = self._build_result(symbol, start, end, time.perf_counter() - t0)
        return result

    # ------------------------------------------------------------------
    # Multi-symbol convenience
    # ------------------------------------------------------------------

    def run_multi(
        self,
        symbols: list[str],
        start:   datetime,
        end:     datetime,
    ) -> dict[str, RunResult]:
        """Run the same strategy independently on multiple symbols."""
        return {s: self.run(s, start, end) for s in symbols}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_result(
        self,
        symbol: str,
        start:  datetime,
        end:    datetime,
        elapsed: float,
    ) -> RunResult:
        all_trades = self._account.closed_trades

        result = RunResult(
            symbol          = symbol,
            timeframe       = self._timeframe,
            strategy_name   = self._strategy.name,
            data_source     = type(self._feed).__name__,
            start           = start,
            end             = end,
            initial_capital = self._account.initial_capital,
            final_capital   = self._account.equity,
            trades          = all_trades,
            equity_curve    = self._account.equity_curve,
        )
        result.max_drawdown_pct = self._compute_max_drawdown()
        return result

    def _compute_max_drawdown(self) -> float:
        curve = [v for _, v in self._account.equity_curve]
        if not curve:
            return 0.0
        peak = curve[0]
        mdd  = 0.0
        for v in curve:
            if v > peak:
                peak = v
            dd = (peak - v) / peak * 100 if peak > 0 else 0.0
            if dd > mdd:
                mdd = dd
        return mdd
