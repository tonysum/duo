"""VectorizedEngine — pandas-based batch backtesting for indicator strategies.

Unlike BacktestEngine (which iterates bar-by-bar), VectorizedEngine feeds
the entire price DataFrame to the strategy at once.  The strategy produces
a signal Series, and the engine applies vectorized position/return logic.

Speed: typically 100x–1000x faster than bar-by-bar for signal-generation-
focused strategies (MA crossovers, RSI, Bollinger, etc.).

Limitation:
  • No intra-bar TP/SL checking.
  • No partial fills or slippage modelling per bar.
  • Suitable for long-only, long/short, or cash strategies.
  • Complex state machines (like amplitude) cannot use this engine.

Strategy contract
-----------------
Instead of ``on_bar()``, vectorised strategies implement:

::

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        \"\"\"
        Parameters
        ----------
        df : pd.DataFrame
            Columns: timestamp, open, high, low, close, volume
            (Index: integer 0..N-1)

        Returns
        -------
        pd.Series of int8, same index as df:
            +1  = long entry (close current short, open long)
            -1  = short entry (close current long, open short)
             0  = flat / hold
        \"\"\"

Usage example
-------------
::

    from backend.backtest.core.vectorized_engine import VectorizedEngine, VectorizedStrategy
    from backend.backtest.feeds import CSVDataFeed

    class MACrossVectorized(VectorizedStrategy):
        def __init__(self, fast=10, slow=50):
            self.fast = fast
            self.slow = slow

        def generate_signals(self, df):
            import pandas as pd
            fast_ma = df['close'].rolling(self.fast).mean()
            slow_ma = df['close'].rolling(self.slow).mean()
            cross_up   = (fast_ma > slow_ma) & (fast_ma.shift(1) <= slow_ma.shift(1))
            cross_down = (fast_ma < slow_ma) & (fast_ma.shift(1) >= slow_ma.shift(1))
            sig = pd.Series(0, index=df.index, dtype='int8')
            sig[cross_up]   = 1
            sig[cross_down] = -1
            return sig

        @classmethod
        def param_space(cls):
            return {"fast": [5, 10, 20], "slow": [30, 50, 100]}

    feed   = CSVDataFeed("/data/AAPL.csv", "AAPL", "1d")
    result = VectorizedEngine(
        feed         = feed,
        strategy     = MACrossVectorized(10, 50),
        symbol       = "AAPL",
        initial_capital = 10_000,
        commission_rate = 0.001,
    ).run(start, end)
    print(result.summary())
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .feed import DataFeed
    from .result import RunResult


# ---------------------------------------------------------------------------
# VectorizedStrategy ABC
# ---------------------------------------------------------------------------

class VectorizedStrategy(ABC):
    """Base class for vectorised (pandas-batch) strategies."""

    @abstractmethod
    def generate_signals(self, df: "pd.DataFrame") -> "pd.Series":
        """Return a +1 / 0 / -1 signal Series aligned to *df*'s index."""

    @classmethod
    def param_space(cls) -> dict[str, list]:
        """Return parameter grid for grid-search (same contract as Strategy)."""
        return {}


# ---------------------------------------------------------------------------
# VectorizedEngine
# ---------------------------------------------------------------------------

class VectorizedEngine:
    """Pandas-based vectorised backtesting engine.

    Parameters
    ----------
    feed:
        Any DataFeed whose load() returns a list of Bars.
    strategy:
        A VectorizedStrategy subclass instance.
    symbol:
        Asset to backtest.
    initial_capital:
        Starting equity.
    commission_rate:
        One-way commission fraction (default 0.001 = 0.1%).
    position_size_pct:
        Fraction of equity to commit per trade (default 1.0 = fully invested).
    allow_short:
        Whether to allow short positions (default False — long-only).
    """

    def __init__(
        self,
        feed:                "DataFeed",
        strategy:            VectorizedStrategy,
        symbol:              str,
        initial_capital:     float = 10_000.0,
        commission_rate:     float = 0.001,
        position_size_pct:   float = 1.0,
        allow_short:         bool  = False,
    ) -> None:
        self._feed      = feed
        self._strategy  = strategy
        self._symbol    = symbol.upper()
        self._capital   = initial_capital
        self._comm      = commission_rate
        self._size_pct  = position_size_pct
        self._allow_short = allow_short

    def run(self, start: datetime, end: datetime) -> "RunResult":
        """Run the strategy and return a RunResult."""
        try:
            import pandas as pd
        except ImportError:
            raise ImportError(
                "VectorizedEngine requires pandas. "
                "Install with: pip install pandas"
            )

        t0 = time.perf_counter()

        # ── Load data ──────────────────────────────────────────────────
        bars = self._feed.load(self._symbol, start, end)
        if not bars:
            return self._empty_result(t0)

        df = pd.DataFrame([{
            "timestamp": b.timestamp,
            "open":  b.open, "high": b.high,
            "low":   b.low,  "close": b.close,
            "volume": b.volume,
        } for b in bars]).reset_index(drop=True)

        # ── Generate signals ───────────────────────────────────────────
        signals = self._strategy.generate_signals(df)

        # ── Vectorised position tracking ───────────────────────────────
        # position: +1 (long), -1 (short), 0 (flat)
        position = pd.Series(0, index=df.index, dtype="int8")
        current_pos = 0
        for i in signals.index:
            sig = signals.iloc[i]
            if sig == 1 and current_pos != 1:
                current_pos = 1
            elif sig == -1 and self._allow_short and current_pos != -1:
                current_pos = -1
            elif sig == -1 and not self._allow_short and current_pos == 1:
                current_pos = 0
            position.iloc[i] = current_pos

        # ── Returns ────────────────────────────────────────────────────
        price_ret = df["close"].pct_change().fillna(0)
        # Position held *into* next bar based on entry-at-close model
        held_position = position.shift(1).fillna(0)
        gross_ret     = held_position * price_ret

        # Apply commission on each position change
        pos_change    = position.diff().fillna(position.iloc[0]).abs()
        trade_entries = pos_change > 0
        net_ret       = gross_ret - (trade_entries * self._comm * 2)

        # ── Equity curve ───────────────────────────────────────────────
        equity = pd.Series(self._capital * (1 + net_ret).cumprod(),
                           index=df.index)

        # ── Compute trade-level stats ──────────────────────────────────
        trade_data = self._extract_trades(df, signals, equity, position)

        # ── Build RunResult ────────────────────────────────────────────
        from .result import RunResult
        result = RunResult(
            symbol           = self._symbol,
            strategy_name    = self._strategy.__class__.__name__,
            strategy_params  = {},
            trades           = trade_data,
            initial_capital  = self._capital,
            equity_curve     = list(zip(df["timestamp"], equity)),
            execution_time   = time.perf_counter() - t0,
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _extract_trades(self, df, signals, equity, position):
        """Build a simple trade list from position changes."""
        from .order import Trade

        trades = []
        in_trade     = False
        entry_idx    = None
        entry_price  = None
        entry_eq     = None
        entry_side   = None

        for i in range(len(df)):
            sig = signals.iloc[i]
            pos = position.iloc[i]
            row = df.iloc[i]

            if not in_trade and pos != 0:
                # Entry
                in_trade    = True
                entry_idx   = i
                entry_price = row["close"]
                entry_eq    = equity.iloc[max(0, i - 1)]
                entry_side  = "long" if pos == 1 else "short"

            elif in_trade and (pos == 0 or
                               (pos == 1 and entry_side == "short") or
                               (pos == -1 and entry_side == "long")):
                # Exit
                exit_price = row["close"]
                if entry_side == "long":
                    pnl_pct = (exit_price - entry_price) / entry_price * 100
                else:
                    pnl_pct = (entry_price - exit_price) / entry_price * 100

                invest  = entry_eq * self._size_pct
                pnl     = invest * pnl_pct / 100

                t = Trade(
                    symbol      = self._symbol,
                    side        = entry_side,
                    entry_time  = df.iloc[entry_idx]["timestamp"],
                    entry_price = entry_price,
                    size        = invest / entry_price if entry_price else 0,
                    invest      = invest,
                    exit_time   = row["timestamp"],
                    exit_price  = exit_price,
                    pnl         = pnl,
                    pnl_pct     = pnl_pct,
                    status      = "closed",
                    exit_reason = "signal",
                )
                trades.append(t)
                in_trade = False

                # New entry in same bar?
                if pos != 0:
                    in_trade    = True
                    entry_idx   = i
                    entry_price = row["close"]
                    entry_eq    = equity.iloc[i]
                    entry_side  = "long" if pos == 1 else "short"

        return trades

    def _empty_result(self, t0: float) -> "RunResult":
        from .result import RunResult
        return RunResult(
            symbol=self._symbol, strategy_name=self._strategy.__class__.__name__,
            strategy_params={}, trades=[], initial_capital=self._capital,
            equity_curve=[], execution_time=time.perf_counter() - t0,
        )
