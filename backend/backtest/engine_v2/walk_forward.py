"""walk_forward.py — Automated walk-forward optimization for engine_v2.

One call completes the full cycle:
  1. Grid search on the training period  → top-N candidates
  2. Single run  on the test period      → validate each candidate
  3. Rank by composite score (train + test)
  4. Return the best combo and a summary table

Usage:
    from backend.backtest.engine_v2.walk_forward import run_walk_forward

    result = run_walk_forward(
        symbol="ETHUSDT",
        train_start="2025-01-01",
        train_end="2025-09-30",
        test_start="2025-10-01",
    )
    print(result.recommendation)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .coin_config import CoinConfig, get_config


@dataclass
class WFCandidate:
    """One parameter combo evaluated on both train and test periods."""
    cooling_h: int
    consolidation_pct: float
    lookback_days: int = 7
    # Train stats
    train_rank: int = 0
    train_ret: float = 0.0
    train_score: float = 0.0
    train_wr: float = 0.0
    train_active: int = 0
    # Test stats
    test_rank: int = 0
    test_ret: float = 0.0
    test_score: float = 0.0
    test_wr: float = 0.0
    test_active: int = 0
    # Combined
    combo_score: float = 0.0   # lower is better (avg rank)


@dataclass
class WalkForwardResult:
    """Full walk-forward analysis result."""
    symbol: str
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    candidates: list[WFCandidate] = field(default_factory=list)
    best: Optional[WFCandidate] = None
    elapsed_s: float = 0.0

    @property
    def recommendation(self) -> str:
        if not self.best:
            return "No valid candidates found."
        b = self.best
        return (
            f"  Best WF combo: cooling={b.cooling_h}h  consol={b.consolidation_pct:.1f}%  lookback={b.lookback_days}d\n"
            f"  Train: ret={b.train_ret:+.1f}%  WR={b.train_wr:.0f}%  (rank #{b.train_rank})\n"
            f"  Test:  ret={b.test_ret:+.1f}%  WR={b.test_wr:.0f}%  (rank #{b.test_rank})\n"
            f"  Combo score: {b.combo_score:.1f} (avg rank, lower=better)"
        )

    def print_table(self, top_n: int = 10) -> None:
        """Print a comparison table of the top-N candidates."""
        header = (
            f"  {'Cool':>4}  {'Cons':>5}  {'Look':>4}  "
            f"{'T-Rank':>6}  {'T-Ret%':>7}  {'T-WR':>5}  "
            f"{'V-Rank':>6}  {'V-Ret%':>7}  {'V-WR':>5}  "
            f"{'Combo':>6}"
        )
        print(f"\n{'='*78}")
        print(f"  🔄 Walk-Forward Results — {self.symbol}  "
              f"(Train: {self.train_start}~{self.train_end}  "
              f"Test: {self.test_start}~{self.test_end})")
        print(f"{'='*78}")
        print(header)
        print("  " + "-" * (len(header) - 2))

        shown = sorted(self.candidates, key=lambda c: c.combo_score)[:top_n]
        for c in shown:
            marker = " ★" if c is self.best else "  "
            print(
                f"{marker}{c.cooling_h:>4}h  {c.consolidation_pct:>4.1f}%  {c.lookback_days:>3}d  "
                f"{c.train_rank:>6}  {c.train_ret:>+7.1f}%  {c.train_wr:>5.0f}%  "
                f"{c.test_rank:>6}  {c.test_ret:>+7.1f}%  {c.test_wr:>5.0f}%  "
                f"{c.combo_score:>6.1f}"
            )
        print(f"{'='*78}")
        print(self.recommendation)
        print(f"  ⏱️  Total elapsed: {self.elapsed_s:.1f}s")


def run_walk_forward(
    symbol: str,
    train_start: str,
    train_end: str,
    test_start: str,
    test_end: Optional[str] = None,
    cooling_values: Optional[list[int]] = None,
    consolidation_values: Optional[list[float]] = None,
    lookback_values: Optional[list[int]] = None,
    top_n: int = 5,
    cfg_override: Optional[CoinConfig] = None,
    initial_capital: float = 10_000.0,
    verbose_runs: bool = False,
) -> WalkForwardResult:
    """Run a complete walk-forward optimization cycle.

    Args:
        symbol:               Trading pair (must be in coin_config.py or use cfg_override).
        train_start:          Training period start (YYYY-MM-DD).
        train_end:            Training period end (YYYY-MM-DD).
        test_start:           Test (validation) period start (YYYY-MM-DD).
        test_end:             Test period end (YYYY-MM-DD); defaults to today.
        cooling_values:       List of cooling period hours to try.
        consolidation_values: List of consolidation thresholds to try.
        top_n:                How many train-top candidates to validate on test period.
        cfg_override:         Optional CoinConfig to use instead of coin_config.py defaults.
        initial_capital:      Starting capital for all runs.
        verbose_runs:         If True, each individual run prints its output.

    Returns:
        WalkForwardResult with ranked candidates and the best combo.
    """
    from .param_optimizer import run_grid_search, score

    t_total = time.perf_counter()

    cfg = cfg_override if cfg_override is not None else get_config(symbol)

    # ── Defaults ──────────────────────────────────────────────────────
    if cooling_values is None:
        cooling_values = [5, 10, 15, 20, 24, 36, 48]
    if consolidation_values is None:
        consolidation_values = [0.5, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0]

    tz = timezone.utc
    tr_start = datetime.fromisoformat(train_start).replace(tzinfo=tz)
    tr_end   = datetime.fromisoformat(train_end).replace(tzinfo=tz)
    te_start = datetime.fromisoformat(test_start).replace(tzinfo=tz)
    te_end   = (
        datetime.fromisoformat(test_end).replace(tzinfo=tz)
        if test_end
        else datetime.now(tz=tz)
    )

    # ── 1. Train grid search ──────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"  🔄 Walk-Forward: {symbol}")
    print(f"  Train: {train_start} → {train_end}")
    print(f"  Test : {test_start} → {te_end.date()}")
    print(f"{'='*60}")
    print("\n  [ Phase 1 ] Training grid search …")

    train_results = run_grid_search(
        symbol=symbol,
        cooling_values=cooling_values,
        consolidation_values=consolidation_values,
        start=tr_start,
        end=tr_end,
        initial_capital=initial_capital,
        cfg_override=cfg,
        lookback_values=lookback_values,
    )

    if not train_results:
        print("  ❌ No valid train results.")
        return WalkForwardResult(
            symbol=symbol,
            train_start=train_start, train_end=train_end,
            test_start=test_start, test_end=str(te_end.date()),
            elapsed_s=time.perf_counter() - t_total,
        )

    # rank by score (index = rank starting from 1)
    train_ranked = sorted(train_results, key=lambda r: -r["score"])
    top_candidates = train_ranked[:top_n]

    # ── 2. Test single runs ───────────────────────────────────────────
    print(f"\n  [ Phase 2 ] Validating top {top_n} combos on test period …\n")

    from .data_feed import DataFeed
    from .execution import Execution
    from .account import Account
    from .runner import Runner
    from .coin_config import resolve_strategy
    from backend.data.postgres import get_postgres_db
    from dataclasses import replace as dc_replace

    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)

    wf_candidates: list[WFCandidate] = []
    test_results_map: dict[tuple, dict] = {}  # (cooling, consol) → result dict

    for i, row in enumerate(top_candidates, 1):
        cooling = row["cooling_h"]
        consol  = row["consolidation_pct"]
        lookback = row.get("lookback_days", cfg.weekly_lookback_days)
        key     = (cooling, consol, lookback)

        cfg_run = dc_replace(cfg,
            cooling_period_hours=cooling,
            consolidation_threshold=consol,
            weekly_lookback_days=lookback,
        )
        strategy = resolve_strategy(cfg_run)
        runner = Runner(
            feed=feed,
            strategy=strategy,
            execution=Execution(feed, strategy, symbol),
            account=Account(initial_capital, strategy,
                            commission_rate=cfg.commission_rate,
                            slippage_pct=cfg.slippage_pct),
            verbose=verbose_runs,
            cooling_period_hours=cooling,
            consolidation_threshold=consol,
            weekly_lookback_days=lookback,
        )
        t0 = time.perf_counter()
        result = runner.run(symbol, te_start, te_end, model=cfg.model)
        dt = time.perf_counter() - t0

        sc = score(result)
        test_results_map[key] = {
            "ret": result.total_return_pct,
            "wr":  result.win_rate * 100,
            "score": sc,
            "active": result.active_trades,
        }
        status = "✅" if result.active_trades >= 3 else "⚠️ "
        print(
            f"  Valid [{i:>2}/{top_n}] "
            f"cooling={cooling}h  consol={consol:.1f}%  "
            f"active={result.active_trades}  "
            f"ret={result.total_return_pct:+.1f}%  "
            f"score={sc:+.1f}  {status}  ({dt:.1f}s)"
        )

    db.close()

    # ── 3. Build ranked candidates ────────────────────────────────────
    # Sort test results by score descending for rank assignment
    test_keys_sorted = sorted(
        test_results_map.keys(),
        key=lambda k: -test_results_map[k]["score"],
    )
    test_rank_map: dict[tuple, int] = {
        k: i for i, k in enumerate(test_keys_sorted, 1)
    }

    for train_rank_idx, row in enumerate(train_ranked, 1):
        key = (row["cooling_h"], row["consolidation_pct"], row.get("lookback_days", cfg.weekly_lookback_days))
        if key not in test_results_map:
            continue
        test_row = test_results_map[key]
        test_rank_idx = test_rank_map[key]

        # combo_score: weighted average — test period counts 2x vs train
        # Both ranks are within the same pool (top_n tested candidates),
        # so they are comparable. Lower = better.
        combo_score = (train_rank_idx + test_rank_idx * 2) / 3.0

        wf_candidates.append(WFCandidate(
            cooling_h=row["cooling_h"],
            consolidation_pct=row["consolidation_pct"],
            lookback_days=row.get("lookback_days", cfg.weekly_lookback_days),
            train_rank=train_rank_idx,
            train_ret=row["return_pct"],
            train_score=row["score"],
            train_wr=row["win_rate_pct"],
            train_active=row["active_trades"],
            test_rank=test_rank_idx,
            test_ret=test_row["ret"],
            test_score=test_row["score"],
            test_wr=test_row["wr"],
            test_active=test_row["active"],
            combo_score=combo_score,
        ))

    best = min(wf_candidates, key=lambda c: c.combo_score) if wf_candidates else None

    wfr = WalkForwardResult(
        symbol=symbol,
        train_start=train_start, train_end=train_end,
        test_start=test_start, test_end=str(te_end.date()),
        candidates=wf_candidates,
        best=best,
        elapsed_s=time.perf_counter() - t_total,
    )
    wfr.print_table()
    return wfr


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse
    import sys
    from .coin_config import COIN_CONFIGS

    all_symbols = list(COIN_CONFIGS.keys())

    parser = argparse.ArgumentParser(
        description="Amplitude Walk-Forward 验证",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python -m backend.backtest.engine_v2.walk_forward --symbol ETHUSDT \\
      --train-start 2025-01-01 --train-end 2025-09-30 \\
      --test-start 2025-10-01

  # 自定义参数范围
  python -m backend.backtest.engine_v2.walk_forward --symbol ETHUSDT \\
      --cooling 5 10 20 --consolidation 1.0 1.5 2.0 --lookback 5 7 10 14
        """,
    )
    parser.add_argument("--symbol", default="ETHUSDT", choices=all_symbols,
                        help="交易对")
    parser.add_argument("--train-start", default="2025-01-01",
                        help="训练期开始 YYYY-MM-DD")
    parser.add_argument("--train-end", default="2025-09-30",
                        help="训练期结束 YYYY-MM-DD")
    parser.add_argument("--test-start", default="2025-10-01",
                        help="测试期开始 YYYY-MM-DD")
    parser.add_argument("--test-end", default=None,
                        help="测试期结束 YYYY-MM-DD (默认: 今天)")
    parser.add_argument("--cooling", type=int, nargs="+", default=None,
                        help="冷却期候选值 (h)，例: --cooling 5 10 20")
    parser.add_argument("--consolidation", type=float, nargs="+", default=None,
                        help="盘整阈值候选值 (%%)，例: --consolidation 1.0 1.5 2.0")
    parser.add_argument("--lookback", type=int, nargs="+", default=None,
                        help="周期回望天数候选值，例: --lookback 5 7 10 14")
    parser.add_argument("--top-n", type=int, default=5,
                        help="训练期 top-N 候选进入测试期 (默认 5)")
    parser.add_argument("--capital", type=float, default=10_000.0,
                        help="初始资金 (默认 10000)")
    parser.add_argument("--update", action="store_true",
                        help="将最优参数自动写回 coins.json")
    args = parser.parse_args()

    result = run_walk_forward(
        symbol=args.symbol.upper(),
        train_start=args.train_start,
        train_end=args.train_end,
        test_start=args.test_start,
        test_end=args.test_end,
        cooling_values=args.cooling,
        consolidation_values=args.consolidation,
        lookback_values=args.lookback,
        top_n=args.top_n,
        initial_capital=args.capital,
    )

    if result.best:
        b = result.best
        today = __import__('datetime').date.today().isoformat()
        note = (
            f"WF {today}: cooling={b.cooling_h}h consol={b.consolidation_pct}% "
            f"lookback={b.lookback_days}d "
            f"(train{b.train_ret:+.0f}% WR={b.train_wr:.0f}%, "
            f"test{b.test_ret:+.0f}% WR={b.test_wr:.0f}%)"
        )
        print(f"\n✅ 最优参数:")
        print(f"   cooling_period_hours={b.cooling_h}")
        print(f"   consolidation_threshold={b.consolidation_pct}")
        print(f"   weekly_lookback_days={b.lookback_days}")
        if args.update:
            from .coin_config import update_extra_json
            update_extra_json(
                symbol=args.symbol.upper(),
                cooling_period_hours=b.cooling_h,
                consolidation_threshold=b.consolidation_pct,
                weekly_lookback_days=b.lookback_days,
                note=note,
                last_optimized=today,
            )
        else:
            print("\n💡 使用 --update 自动写入 coins.json")
    else:
        print("❌ 没有有效候选")
        sys.exit(1)


if __name__ == "__main__":
    main()
