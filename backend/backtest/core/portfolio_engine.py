"""PortfolioEngine — run a strategy across multiple symbols with shared capital.

Compared to running BacktestEngine per-symbol independently, PortfolioEngine
uses a single Account shared across all symbols, which means:

  • One symbol opening a position reduces capital available for others.
  • max_open_positions limits total concurrent holdings.
  • Closing one position releases capital back to the pool.

allocation_mode:
  • "equal" — allocate equal fraction (1/max_open_positions) per signal.
  • "score"  — strategy.score(bar, account) → float determines fraction.

Usage
-----
::

    from backend.backtest.core import Account
    from backend.backtest.core.portfolio_engine import PortfolioEngine
    from backend.backtest.feeds import PostgresDataFeed
    from backend.backtest.brokers import OHLCBroker
    from backend.backtest.strategies.examples.ma_cross import MACrossStrategy

    engine = PortfolioEngine(
        feed              = PostgresDataFeed(),
        strategy          = MACrossStrategy(fast=10, slow=50),
        broker            = OHLCBroker(),
        account           = Account(initial_capital=50_000),
        symbols           = ["ETHUSDT", "BTCUSDT", "SOLUSDT"],
        max_open_positions = 3,
        timeframe          = "1h",
    )
    result = engine.run(start, end)
    result.print_summary()
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .account import Account
from .bar import Bar
from .broker import Broker
from .feed import DataFeed
from .result import RunResult
from .strategy import Strategy


# ---------------------------------------------------------------------------
# PortfolioResult
# ---------------------------------------------------------------------------

@dataclass
class PortfolioResult:
    """Aggregate result across multiple symbols."""

    symbols:          list[str]
    symbol_results:   dict[str, RunResult]    # per-symbol breakdown
    initial_capital:  float
    final_capital:    float
    execution_time:   float

    # ── Aggregated metrics ────────────────────────────────────────────
    @property
    def total_return_pct(self) -> float:
        return (self.final_capital / self.initial_capital - 1) * 100

    @property
    def total_active_trades(self) -> int:
        return sum(r.active_trades for r in self.symbol_results.values())

    @property
    def total_winning_trades(self) -> int:
        return sum(r.winning_trades for r in self.symbol_results.values())

    @property
    def total_losing_trades(self) -> int:
        return sum(r.losing_trades for r in self.symbol_results.values())

    @property
    def overall_win_rate(self) -> float:
        n = self.total_active_trades
        return self.total_winning_trades / n if n > 0 else 0.0

    @property
    def max_drawdown_pct(self) -> float:
        """Peak-to-trough over the combined equity curve (approximate)."""
        all_curves = [
            r.equity_curve for r in self.symbol_results.values()
            if r.equity_curve
        ]
        if not all_curves:
            return 0.0
        # Simple: take the worst individual symbol drawdown
        return max(r.max_drawdown_pct for r in self.symbol_results.values())

    def print_summary(self) -> None:
        """Print a per-symbol + aggregate summary table."""
        print(f"\n{'='*72}")
        print(f"  Portfolio Result  —  {len(self.symbols)} symbols")
        print(f"{'='*72}")
        print(f"  {'Symbol':<12}  {'Act':>3}  {'W':>2}  {'L':>2}  "
              f"{'WR%':>5}  {'Ret%':>9}  {'MaxDD%':>7}")
        print(f"  {'-'*62}")
        for sym in self.symbols:
            r = self.symbol_results.get(sym)
            if not r:
                print(f"  {sym:<12}  (no result)")
                continue
            print(
                f"  {sym:<12}  {r.active_trades:>3}  "
                f"{r.winning_trades:>2}  {r.losing_trades:>2}  "
                f"{r.win_rate_pct:>5.1f}  "
                f"{r.total_return_pct:>+9.2f}%  "
                f"{r.max_drawdown_pct:>6.1f}%"
            )
        print(f"  {'-'*62}")
        print(
            f"  {'TOTAL':<12}  {self.total_active_trades:>3}  "
            f"{self.total_winning_trades:>2}  {self.total_losing_trades:>2}  "
            f"{self.overall_win_rate*100:>5.1f}  "
            f"{self.total_return_pct:>+9.2f}%"
        )
        print(f"\n  Final capital   : ${self.final_capital:,.2f}")
        print(f"  Initial capital : ${self.initial_capital:,.2f}")
        print(f"  Execution       : {self.execution_time:.1f}s")
        print(f"{'='*72}\n")


# ---------------------------------------------------------------------------
# PortfolioEngine
# ---------------------------------------------------------------------------

class PortfolioEngine:
    """Run one strategy on multiple symbols with a shared capital pool.

    Parameters
    ----------
    feed:
        DataFeed capable of loading bars for any of the given symbols.
    strategy:
        A single Strategy instance (same params applied to all symbols).
    broker:
        Broker instance.
    account:
        Shared Account (capital is drawn from and returned to this).
    symbols:
        List of symbols to trade.
    max_open_positions:
        Maximum concurrent positions across all symbols (default: len(symbols)).
    timeframe:
        Timeframe to request from the feed.
    allocation_mode:
        "equal" — each position uses 1/max_open_positions of initial capital.
        Reserved for future "score" mode.
    verbose:
        Print trade events during backtest.
    """

    def __init__(
        self,
        feed:               DataFeed,
        strategy:           Strategy,
        broker:             Broker,
        account:            Account,
        symbols:            list[str],
        max_open_positions: int  = 0,   # 0 = no limit
        timeframe:          str  = "1h",
        allocation_mode:    str  = "equal",
        verbose:            bool = False,
    ) -> None:
        self._feed    = feed
        self._strategy = strategy
        self._broker  = broker
        self._account = account
        self._symbols = [s.upper() for s in symbols]
        self._max_pos = max_open_positions or len(symbols)
        self._tf      = timeframe
        self._alloc   = allocation_mode
        self._verbose = verbose

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self, start: datetime, end: datetime) -> PortfolioResult:
        """Run portfolio backtest over [start, end]."""
        t0 = time.perf_counter()
        initial_capital = self._account.equity

        print(f"\n{'='*60}")
        print(f"  PortfolioEngine — {len(self._symbols)} symbols")
        print(f"  Period     : {start.date()} → {end.date()}")
        print(f"  Capital    : ${initial_capital:,.0f}  (shared)")
        print(f"  Max pos    : {self._max_pos}")
        print(f"{'='*60}\n")

        # ── Load bars for all symbols ──────────────────────────────────
        all_bars: dict[str, list[Bar]] = {}
        for sym in self._symbols:
            print(f"  Loading {sym} ...", end=" ", flush=True)
            try:
                bars = self._feed.load(sym, start, end, timeframe=self._tf)
                all_bars[sym] = bars
                print(f"{len(bars)} bars ✓")
            except Exception as e:
                all_bars[sym] = []
                print(f"⚠ {e}")

        # ── Build merged, sorted timeline ──────────────────────────────
        events: list[tuple[datetime, str, Bar]] = []
        for sym, bars in all_bars.items():
            for i, bar in enumerate(bars):
                next_bar = bars[i + 1] if i + 1 < len(bars) else None
                events.append((bar.timestamp, sym, bar, next_bar))  # type: ignore[arg-type]

        events.sort(key=lambda e: e[0])

        # ── Time-loop ─────────────────────────────────────────────────
        open_trades: dict[str, list] = defaultdict(list)   # sym → trades
        sym_trades:  dict[str, list] = defaultdict(list)   # collected per symbol
        sym_equity:  dict[str, list] = defaultdict(list)   # equity snapshots
        self._strategy.on_start(self._account.view())

        for ts, sym, bar, next_bar in events:
            acct_view = self._account.view()

            # 1. Check exits for all open trades of this symbol
            sym_open = open_trades.get(sym, [])
            if sym_open:
                exits = self._broker.check_exits(sym_open, bar)
                for trade, reason, exit_price in exits:
                    self._account.close_trade(trade, exit_price, reason)
                    trade.exit_reason = reason
                    sym_trades[sym].append(trade)
                    sym_open.remove(trade)
                    if self._verbose:
                        print(f"  EXIT  {sym} {reason:>2}  @ {exit_price:.4f}  "
                              f"pnl={trade.pnl:+.2f}")

            # 2. Count total open across all symbols
            total_open = sum(len(v) for v in open_trades.values())

            # 3. Strategy signal
            orders = self._strategy.on_bar(bar, acct_view)

            # 4. Try fill
            if orders and total_open < self._max_pos:
                for order in orders:
                    if sym in open_trades and open_trades[sym]:
                        continue    # already in this symbol
                    fill = self._broker.try_fill(order, bar, next_bar)
                    if fill.filled:
                        alloc = initial_capital / self._max_pos
                        trade = self._account.open_trade(
                            order     = order,
                            fill      = fill,
                            invest    = min(alloc, self._account.equity * 0.95),
                        )
                        if trade is not None:
                            open_trades[sym].append(trade)
                            if self._verbose:
                                print(f"  ENTRY {sym:<12} @ {fill.fill_price:.4f}")
                        break   # one order per bar per symbol

            # 5. Equity snapshot (once per day)
            sym_equity[sym].append((ts, self._account.equity))

        # Close remaining
        for sym, trades in list(open_trades.items()):
            if all_bars.get(sym):
                last_bar = all_bars[sym][-1]
                for trade in trades:
                    self._account.close_trade(trade, last_bar.close, "end")
                    sym_trades[sym].append(trade)

        self._strategy.on_end(self._account.view())

        # ── Build per-symbol RunResult ─────────────────────────────────
        symbol_results: dict[str, RunResult] = {}
        for sym in self._symbols:
            symbol_results[sym] = RunResult(
                symbol          = sym,
                strategy_name   = self._strategy.__class__.__name__,
                strategy_params = {},
                trades          = sym_trades.get(sym, []),
                initial_capital = initial_capital / len(self._symbols),
                equity_curve    = sym_equity.get(sym, []),
            )

        elapsed = time.perf_counter() - t0
        result  = PortfolioResult(
            symbols          = self._symbols,
            symbol_results   = symbol_results,
            initial_capital  = initial_capital,
            final_capital    = self._account.equity,
            execution_time   = elapsed,
        )
        result.print_summary()
        return result
