"""WalkForwardOptimizer — train/test split grid search for any Strategy.

Runs a grid search on the training period, picks the top-N candidates,
validates each on the test period, and selects the best using a weighted
combo_score (test period counts 2×).

Usage
-----
::

    from backend.backtest.optimizer import WalkForwardOptimizer
    from backend.backtest.feeds import PostgresDataFeed
    from backend.backtest.brokers import OHLCBroker
    from my_strategies import MACrossStrategy

    wf = WalkForwardOptimizer(
        strategy_cls = MACrossStrategy,
        feed         = PostgresDataFeed(),
        symbol       = "ETHUSDT",
        train_start  = datetime(2025, 1, 1, tzinfo=timezone.utc),
        train_end    = datetime(2025, 9, 30, tzinfo=timezone.utc),
        test_start   = datetime(2025, 10, 1, tzinfo=timezone.utc),
        test_end     = datetime(2025, 12, 31, tzinfo=timezone.utc),
        top_n        = 10,
    )
    result = wf.run()
    print(result.best_params)
    print(result.best_test_score)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Type

from .grid_search import GridSearchOptimizer, GridSearchResult, default_score
from ..core.broker import Broker
from ..core.feed import DataFeed
from ..core.result import RunResult
from ..core.strategy import Strategy


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class WFCandidate:
    """A single walk-forward candidate — trained and tested."""

    params:         dict
    train_rank:     int        # 0-indexed rank in training set (lower = better)
    train_score:    float
    train_ret:      float
    train_wr:       float
    train_active:   int
    test_rank:      int        # 0-indexed rank in test set (lower = better)
    test_score:     float
    test_ret:       float
    test_wr:        float
    test_active:    int
    combo_score:    float      # weighted avg: (train_rank + test_rank×2) / 3


@dataclass
class WalkForwardResult:
    """Output of a complete walk-forward run."""

    symbol:          str
    strategy_name:   str
    train_start:     datetime
    train_end:       datetime
    test_start:      datetime
    test_end:        datetime
    top_n:           int

    candidates:      list[WFCandidate] = field(default_factory=list)
    train_results:   list[GridSearchResult] = field(default_factory=list)

    @property
    def best(self) -> WFCandidate | None:
        if not self.candidates:
            return None
        return min(self.candidates, key=lambda c: c.combo_score)

    @property
    def best_params(self) -> dict:
        return self.best.params if self.best else {}

    @property
    def best_test_score(self) -> float:
        return self.best.test_score if self.best else 0.0

    def print_summary(self) -> None:
        cands = sorted(self.candidates, key=lambda c: c.combo_score)
        best  = cands[0] if cands else None

        print(f"\n{'='*75}")
        print(f"  Walk-Forward: {self.strategy_name}  {self.symbol}")
        print(f"  Train:  {self.train_start.date()} → {self.train_end.date()}")
        print(f"  Test :  {self.test_start.date()} → {self.test_end.date()}")
        print(f"  Top-N : {self.top_n}")
        print(f"{'='*75}")

        param_keys = list(self.best_params.keys()) if best else []
        header     = "  ".join(f"{k:>7}" for k in param_keys)
        print(f"\n  {'#':>3}  {header}  {'TR':>3}  {'TSc':>7}  {'TstR':>4}  {'TstSc':>7}  {'Combo':>7}")
        print(f"  {'-'*70}")

        for i, c in enumerate(cands[:10], 1):
            vals = "  ".join(f"{v:>7}" for v in c.params.values())
            print(
                f"  {i:>3}  {vals}  "
                f"{c.train_rank:>3}  "
                f"{c.train_score:>+7.2f}  "
                f"{c.test_rank:>4}  "
                f"{c.test_score:>+7.2f}  "
                f"{c.combo_score:>7.3f}"
            )

        if best:
            print(f"\n  ★ Best params: {best.params}")
            print(f"    Train : ret={best.train_ret:+.1f}%  WR={best.train_wr:.0f}%  trades={best.train_active}")
            print(f"    Test  : ret={best.test_ret:+.1f}%  WR={best.test_wr:.0f}%  trades={best.test_active}")
        print(f"{'='*75}\n")


# ---------------------------------------------------------------------------
# Optimizer
# ---------------------------------------------------------------------------

class WalkForwardOptimizer:
    """Train-then-test walk-forward parameter selection.

    Algorithm
    ---------
    1. Run GridSearchOptimizer on [train_start, train_end].
    2. Take the top-N scoring combos (by training score).
    3. Run each on [test_start, test_end].
    4. Rank both train and test sets.
    5. ``combo_score = (train_rank + test_rank × 2) / 3``
       — test period counts 2× more than training.
    6. Return the candidate with the lowest combo_score.

    Parameters
    ----------
    top_n:
        Number of training winners to validate on the test set (default 10).
    scoring_fn:
        Optional custom scoring function.  Defaults to :func:`default_score`.
    """

    def __init__(
        self,
        strategy_cls:    Type[Strategy],
        feed:            DataFeed,
        symbol:          str,
        train_start:     datetime,
        train_end:       datetime,
        test_start:      datetime,
        test_end:        datetime,
        broker_cls:      Type[Broker] | None = None,
        initial_capital: float = 10_000.0,
        timeframe:       str   = "1h",
        top_n:           int   = 10,
        scoring_fn:      Callable[[RunResult], float] | None = None,
        param_overrides: dict[str, list] | None = None,
        broker_kwargs:   dict | None = None,
        verbose:         bool = True,
    ) -> None:
        self._strategy_cls    = strategy_cls
        self._feed            = feed
        self._symbol          = symbol.upper()
        self._train_start     = train_start
        self._train_end       = train_end
        self._test_start      = test_start
        self._test_end        = test_end
        self._broker_cls      = broker_cls
        self._initial_capital = initial_capital
        self._timeframe       = timeframe
        self._top_n           = top_n
        self._scoring_fn      = scoring_fn or default_score
        self._param_overrides = param_overrides
        self._broker_kw       = broker_kwargs or {}
        self._verbose         = verbose

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self) -> WalkForwardResult:
        """Execute the full walk-forward optimisation."""
        t0 = time.perf_counter()

        # ── Phase 1: train ────────────────────────────────────────────
        print(f"\n📊 Walk-Forward Phase 1/2 — Training: "
              f"{self._train_start.date()} → {self._train_end.date()}")

        train_opt = GridSearchOptimizer(
            strategy_cls    = self._strategy_cls,
            feed            = self._feed,
            symbol          = self._symbol,
            start           = self._train_start,
            end             = self._train_end,
            broker_cls      = self._broker_cls,
            initial_capital = self._initial_capital,
            timeframe       = self._timeframe,
            scoring_fn      = self._scoring_fn,
            param_overrides = self._param_overrides,
            broker_kwargs   = self._broker_kw,
            verbose         = self._verbose,
        )
        train_results = train_opt.run()
        valid_train   = [r for r in train_results if r.active_trades >= 3]
        top_candidates = valid_train[:self._top_n]

        if not top_candidates:
            print("⚠️  No valid candidates from training phase.")
            return WalkForwardResult(
                symbol        = self._symbol,
                strategy_name = self._strategy_cls.__name__,
                train_start   = self._train_start,
                train_end     = self._train_end,
                test_start    = self._test_start,
                test_end      = self._test_end,
                top_n         = self._top_n,
                train_results = train_results,
            )

        # ── Phase 2: test ─────────────────────────────────────────────
        print(f"\n📊 Walk-Forward Phase 2/2 — Testing top-{len(top_candidates)}: "
              f"{self._test_start.date()} → {self._test_end.date()}")

        test_pairs: list[tuple[GridSearchResult, RunResult]] = []
        for i, cand in enumerate(top_candidates, 1):
            print(f"  [{i:>2}/{len(top_candidates)}] Testing {cand.params} …", end=" ", flush=True)
            t_test = time.perf_counter()
            try:
                test_result = self._run_one(cand.params, self._test_start, self._test_end)
                elapsed = time.perf_counter() - t_test
                sc = self._scoring_fn(test_result)
                print(f"score={sc:+.2f}  ret={test_result.total_return_pct:+.1f}%  ({elapsed:.1f}s)")
                test_pairs.append((cand, test_result))
            except Exception as e:
                print(f"⚠  ERROR: {e}")

        # ── Phase 3: rank and combine ─────────────────────────────────
        # Test rank: by test score descending
        test_scored = sorted(
            test_pairs,
            key=lambda x: -self._scoring_fn(x[1]),
        )
        test_rank_map: dict[int, int] = {
            id(pair[0]): rank for rank, pair in enumerate(test_scored)
        }

        wf_result = WalkForwardResult(
            symbol        = self._symbol,
            strategy_name = self._strategy_cls.__name__,
            train_start   = self._train_start,
            train_end     = self._train_end,
            test_start    = self._test_start,
            test_end      = self._test_end,
            top_n         = self._top_n,
            train_results = train_results,
        )

        for train_rank, (train_cand, test_res) in enumerate(test_pairs):
            test_rank = test_rank_map[id(train_cand)]
            test_sc   = self._scoring_fn(test_res)
            # combo_score: lower = better (test counts 2×)
            combo = (train_rank + test_rank * 2) / 3.0

            wf_result.candidates.append(WFCandidate(
                params        = train_cand.params,
                train_rank    = train_rank,
                train_score   = train_cand.score,
                train_ret     = train_cand.return_pct,
                train_wr      = train_cand.win_rate_pct,
                train_active  = train_cand.active_trades,
                test_rank     = test_rank,
                test_score    = test_sc,
                test_ret      = test_res.total_return_pct,
                test_wr       = test_res.win_rate_pct,
                test_active   = test_res.active_trades,
                combo_score   = combo,
            ))

        elapsed_total = time.perf_counter() - t0
        print(f"\n⏱️  Walk-Forward complete ({elapsed_total:.1f}s total)")
        wf_result.print_summary()
        return wf_result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _run_one(self, params: dict, start: datetime, end: datetime) -> RunResult:
        from ..core.account import Account
        from ..core.engine import BacktestEngine
        from ..brokers.ohlc_broker import OHLCBroker

        strategy = self._strategy_cls(**params)
        broker   = (self._broker_cls or OHLCBroker)(**self._broker_kw)
        account  = Account(self._initial_capital)
        engine   = BacktestEngine(
            feed      = self._feed,
            strategy  = strategy,
            broker    = broker,
            account   = account,
            timeframe = self._timeframe,
        )
        return engine.run(self._symbol, start, end)
