"""GridSearchOptimizer — generic exhaustive grid search for any Strategy.

Works with any class that implements Strategy.param_space().
Results can be fed directly into WalkForwardOptimizer.

Usage
-----
::

    from backend.backtest.optimizer import GridSearchOptimizer
    from backend.backtest.core import Account
    from backend.backtest.feeds import PostgresDataFeed
    from backend.backtest.brokers import OHLCBroker
    from my_strategies import MACrossStrategy

    opt = GridSearchOptimizer(
        strategy_cls = MACrossStrategy,
        feed         = PostgresDataFeed(),
        broker_cls   = OHLCBroker,
        symbol       = "ETHUSDT",
        start        = datetime(2025, 1, 1, tzinfo=timezone.utc),
        end          = datetime(2025, 9, 30, tzinfo=timezone.utc),
        initial_capital = 10_000.0,
    )
    results = opt.run()              # sorted best → worst by score
    opt.print_top(results, n=10)
    opt.save_csv(results, "reports/ma_cross_opt.csv")
"""
from __future__ import annotations

import csv
import itertools
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Type

from ..core.account import Account
from ..core.broker import Broker
from ..core.engine import BacktestEngine
from ..core.feed import DataFeed
from ..core.result import RunResult
from ..core.strategy import Strategy


# ---------------------------------------------------------------------------
# Default scoring function (mirrors engine_v2.param_optimizer logic)
# ---------------------------------------------------------------------------

def default_score(result: RunResult) -> float:
    """Composite score balancing return, win-rate, profit factor and max drawdown.

    Score = return%
          + (WR - 50%) × 20           # win-rate bonus, zero below 50%
          + min((PF - 1) × 5, 10)     # profit-factor bonus, capped at +10
          - max(0, (MaxDD - 60%)^1.5 × 0.3)   # drawdown penalty above 60%

    Strategies with fewer than 3 active trades are hard-rejected (score = -999).
    """
    if result.active_trades < 3:
        return -999.0

    sc = result.total_return_pct

    # Win-rate bonus
    sc += max(0.0, (result.win_rate_pct - 50.0) * 0.2)

    # Profit-factor bonus (capped)
    pf = result.profit_factor
    if pf and pf != float("inf"):
        sc += min((pf - 1.0) * 5.0, 10.0)

    # Max-drawdown penalty
    dd_excess = result.max_drawdown_pct - 60.0
    if dd_excess > 0:
        sc -= dd_excess ** 1.5 * 0.3

    return sc


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class GridSearchResult:
    """One row in the grid-search leaderboard."""

    params:       dict           # the parameter set used
    score:        float
    return_pct:   float
    win_rate_pct: float
    active_trades: int
    winning_trades: int
    losing_trades:  int
    profit_factor:  float
    sharpe_ratio:   float
    max_drawdown_pct: float
    expectancy_pct:   float
    elapsed_s:        float
    run_result:       RunResult = field(repr=False)   # full result for further analysis

    # Convenience
    def as_dict(self) -> dict:
        d = dict(self.params)
        d.update({
            "score":           round(self.score, 4),
            "return_pct":      round(self.return_pct, 4),
            "win_rate_pct":    round(self.win_rate_pct, 2),
            "active_trades":   self.active_trades,
            "winning_trades":  self.winning_trades,
            "losing_trades":   self.losing_trades,
            "profit_factor":   round(self.profit_factor, 4),
            "sharpe_ratio":    round(self.sharpe_ratio, 4),
            "max_drawdown_pct": round(self.max_drawdown_pct, 4),
            "expectancy_pct":  round(self.expectancy_pct, 4),
            "elapsed_s":       round(self.elapsed_s, 2),
        })
        return d


# ---------------------------------------------------------------------------
# Optimizer
# ---------------------------------------------------------------------------

class GridSearchOptimizer:
    """Exhaustive grid search over Strategy.param_space() cartesian product.

    Parameters
    ----------
    strategy_cls:
        A Strategy subclass.  Must implement ``param_space()`` returning a
        non-empty dict, or you must supply *param_overrides*.
    feed:
        DataFeed instance (connected).
    broker_cls:
        Broker class to instantiate for each run (default: OHLCBroker).
    symbol:
        Asset to run on.
    start, end:
        Backtest period.
    initial_capital:
        Starting equity.
    timeframe:
        Bar timeframe forwarded to feed.load() and BacktestEngine.
    scoring_fn:
        Custom scoring function ``(RunResult) -> float``.
        Defaults to :func:`default_score`.
    param_overrides:
        Explicitly supply the parameter grid, ignoring ``param_space()``.
        Format: ``{"fast": [5, 10], "slow": [20, 50]}``.
    broker_kwargs:
        Extra kwargs forwarded to ``broker_cls(**broker_kwargs)``.
    verbose:
        Print progress for each combination.
    """

    def __init__(
        self,
        strategy_cls:    Type[Strategy],
        feed:            DataFeed,
        symbol:          str,
        start:           datetime,
        end:             datetime,
        broker_cls:      Type[Broker] | None = None,
        initial_capital: float = 10_000.0,
        timeframe:       str   = "1h",
        scoring_fn:      Callable[[RunResult], float] | None = None,
        param_overrides: dict[str, list] | None = None,
        broker_kwargs:   dict | None = None,
        verbose:         bool = True,
    ) -> None:
        from ..brokers.ohlc_broker import OHLCBroker
        self._strategy_cls    = strategy_cls
        self._feed            = feed
        self._symbol          = symbol.upper()
        self._start           = start
        self._end             = end
        self._broker_cls      = broker_cls or OHLCBroker
        self._initial_capital = initial_capital
        self._timeframe       = timeframe
        self._scoring_fn      = scoring_fn or default_score
        self._param_space     = param_overrides or strategy_cls.param_space()
        self._broker_kw       = broker_kwargs or {}
        self._verbose         = verbose

        if not self._param_space:
            raise ValueError(
                f"{strategy_cls.__name__}.param_space() returned empty dict. "
                "Either implement param_space() or pass param_overrides."
            )

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self) -> list[GridSearchResult]:
        """Run all parameter combinations and return sorted results (best first)."""
        keys   = list(self._param_space.keys())
        values = list(self._param_space.values())
        combos = list(itertools.product(*values))
        total  = len(combos)

        print(f"\n{'='*65}")
        print(f"  GridSearch — {self._strategy_cls.__name__} on {self._symbol}")
        print(f"  Period : {self._start.date()} → {self._end.date()}")
        print(f"  Params : {keys}")
        print(f"  Combos : {total}")
        print(f"{'='*65}\n")

        results: list[GridSearchResult] = []
        t_scan  = time.perf_counter()
        completed = 0
        elapsed_sum = 0.0

        for i, combo in enumerate(combos, 1):
            params = dict(zip(keys, combo))
            t0     = time.perf_counter()

            try:
                result = self._run_one(params)
            except Exception as e:
                if self._verbose:
                    print(f"  [{i:>4}/{total}] {params}  ⚠  ERROR: {e}")
                continue

            sc      = self._scoring_fn(result)
            elapsed = time.perf_counter() - t0

            completed    += 1
            elapsed_sum  += elapsed
            avg_time      = elapsed_sum / completed
            remaining     = total - i
            eta_str       = f"  ETA ~{int(avg_time * remaining)}s" if remaining > 0 else ""

            gr = GridSearchResult(
                params          = params,
                score           = sc,
                return_pct      = result.total_return_pct,
                win_rate_pct    = result.win_rate_pct,
                active_trades   = result.active_trades,
                winning_trades  = result.winning_trades,
                losing_trades   = result.losing_trades,
                profit_factor   = result.profit_factor,
                sharpe_ratio    = result.sharpe_ratio,
                max_drawdown_pct = result.max_drawdown_pct,
                expectancy_pct  = result.expectancy_pct,
                elapsed_s       = elapsed,
                run_result      = result,
            )
            results.append(gr)

            if self._verbose:
                ok = "✅" if result.active_trades >= 3 else "⚠️ "
                param_str = "  ".join(f"{k}={v}" for k, v in params.items())
                print(
                    f"  [{i:>4}/{total}] {param_str:<40}  "
                    f"act={result.active_trades:>3}  "
                    f"ret={result.total_return_pct:>+8.2f}%  "
                    f"score={sc:>+8.2f}  "
                    f"{ok}  ({elapsed:.1f}s){eta_str}"
                )

        results.sort(key=lambda r: -r.score)
        total_elapsed = time.perf_counter() - t_scan
        print(f"\n⏱️  Grid search complete: {len(results)}/{total} combos  ({total_elapsed:.1f}s total)")
        return results

    # ------------------------------------------------------------------
    # Display helpers
    # ------------------------------------------------------------------

    def print_top(self, results: list[GridSearchResult], n: int = 10) -> None:
        """Print the top-N results in a formatted table."""
        keys = list(self._param_space.keys())
        top  = [r for r in results if r.active_trades >= 3][:n]

        print(f"\n{'='*80}")
        print(f"  🏆 TOP {len(top)} (active_trades ≥ 3)")
        print(f"{'='*80}")
        param_header = "  ".join(f"{k:>8}" for k in keys)
        print(f"  Rank  {param_header}  {'Act':>3}  {'W':>2}  {'L':>2}  {'WR%':>5}  "
              f"{'Ret%':>8}  {'PF':>5}  {'Score':>8}")
        print(f"  {'-'*76}")

        for rank, r in enumerate(top, 1):
            pf_str = f"{r.profit_factor:>5.2f}" if r.profit_factor < 99 else " ≥99 "
            param_vals = "  ".join(f"{v:>8}" for v in r.params.values())
            print(
                f"  {rank:>3}.  {param_vals}  "
                f"{r.active_trades:>3}  "
                f"{r.winning_trades:>2}  {r.losing_trades:>2}  "
                f"{r.win_rate_pct:>5.1f}  "
                f"{r.return_pct:>+8.2f}%  "
                f"{pf_str}  "
                f"{r.score:>+8.2f}"
            )
        print(f"{'='*80}\n")

    @staticmethod
    def save_csv(results: list[GridSearchResult], path: str) -> None:
        """Save all results to a CSV file."""
        from pathlib import Path
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        rows = [r.as_dict() for r in results]
        if not rows:
            print("⚠️  No results to save.")
            return
        with open(p, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        print(f"📁 已保存 {len(rows)} 行 → {p}")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _run_one(self, params: dict) -> RunResult:
        strategy = self._strategy_cls(**params)
        broker   = self._broker_cls(**self._broker_kw)
        account  = Account(self._initial_capital)
        engine   = BacktestEngine(
            feed      = self._feed,
            strategy  = strategy,
            broker    = broker,
            account   = account,
            timeframe = self._timeframe,
        )
        return engine.run(self._symbol, self._start, self._end)
