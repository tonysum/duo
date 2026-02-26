"""verify_consistency.py — Compare engine_v2 vs AmplitudeV2Adapter output.

Runs the same symbol + date range through both paths and prints a side-by-side
diff table.  All key metrics should match exactly (or within floating-point tolerance).

Usage
-----
::

    cd /path/to/duo
    python -m backend.backtest.scripts.verify_consistency \
        --symbol ETHUSDT \
        --start  2025-01-01 \
        --end    2026-01-01
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone


def _run_v2_direct(symbol: str, start: datetime, end: datetime):
    """Run engine_v2 directly and return its native RunResult."""
    from backend.data.postgres import get_postgres_db
    from backend.backtest.engine_v2.data_feed import DataFeed
    from backend.backtest.engine_v2.execution import Execution
    from backend.backtest.engine_v2.account import Account
    from backend.backtest.engine_v2.runner import Runner
    from backend.backtest.engine_v2.coin_config import get_config, resolve_strategy

    cfg      = get_config(symbol)
    strategy = resolve_strategy(cfg)
    db       = get_postgres_db()
    db.connect()
    feed      = DataFeed(db)
    execution = Execution(feed, strategy, symbol)
    account   = Account(10_000.0, strategy,
                        commission_rate=cfg.commission_rate,
                        slippage_pct=cfg.slippage_pct)
    runner = Runner(
        feed=feed, strategy=strategy,
        execution=execution, account=account,
        verbose=False,
        cooling_period_hours=cfg.cooling_period_hours,
        consolidation_threshold=cfg.consolidation_threshold,
        weekly_lookback_days=cfg.weekly_lookback_days,
    )
    try:
        return runner.run(symbol, start, end, model=cfg.model)
    finally:
        db.close()


def _run_adapter(symbol: str, start: datetime, end: datetime):
    """Run via AmplitudeV2Adapter → core.RunResult."""
    from backend.backtest.strategies.amplitude_adapter import AmplitudeV2Adapter
    adapter = AmplitudeV2Adapter(symbol, initial_capital=10_000.0)
    return adapter.run(start, end)


# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------

TOL = 1e-6   # relative tolerance for float comparison


def _rel_diff(a: float, b: float) -> float:
    denominator = max(abs(a), abs(b), 1e-10)
    return abs(a - b) / denominator


def _check(label: str, v2_val, adp_val, tol: float = TOL) -> bool:
    """Print one comparison row.  Returns True if within tolerance."""
    if isinstance(v2_val, float) and isinstance(adp_val, float):
        ok = _rel_diff(v2_val, adp_val) <= tol
    else:
        ok = v2_val == adp_val

    status = "✅" if ok else "❌"
    print(f"  {status}  {label:<35}  v2={v2_val!r:<18}  adapter={adp_val!r}")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="engine_v2 vs AmplitudeV2Adapter consistency check")
    parser.add_argument("--symbol",  default="ETHUSDT")
    parser.add_argument("--start",   default="2025-01-01")
    parser.add_argument("--end",     default=None)
    args = parser.parse_args()

    tz    = timezone.utc
    start = datetime.fromisoformat(args.start).replace(tzinfo=tz)
    end   = (datetime.fromisoformat(args.end).replace(tzinfo=tz)
             if args.end else datetime.now(tz=tz))

    symbol = args.symbol.upper()
    print(f"\n{'='*70}")
    print(f"  Consistency check: {symbol}  [{args.start} → {end.date()}]")
    print(f"{'='*70}\n")

    print("  [1/2] Running engine_v2 directly …")
    v2 = _run_v2_direct(symbol, start, end)

    print("  [2/2] Running AmplitudeV2Adapter …")
    adp = _run_adapter(symbol, start, end)

    # ── Comparison ──────────────────────────────────────────────────────
    print(f"\n  {'Field':<35}  {'v2':<18}  {'adapter'}")
    print(f"  {'-'*70}")
    failures = []

    def chk(label, v2_val, adp_val, tol=TOL):
        ok = _check(label, v2_val, adp_val, tol)
        if not ok:
            failures.append(label)

    # Capital
    chk("initial_capital",          v2.initial_capital,             adp.initial_capital)
    chk("final_capital",            round(v2.final_capital, 4),    round(adp.final_capital, 4))
    chk("total_return_pct",         round(v2.total_return_pct, 4), round(adp.total_return_pct, 4))

    # Trades
    chk("active_trades",            v2.active_trades,               adp.active_trades)
    chk("winning_trades",           v2.winning_trades,              adp.winning_trades)
    chk("losing_trades",            v2.losing_trades,               adp.losing_trades)
    chk("win_rate",                 round(v2.win_rate, 6),          round(adp.win_rate, 6))

    # Risk
    chk("max_drawdown_pct",         round(v2.max_drawdown_pct, 4), round(adp.max_drawdown_pct, 4))
    chk("profit_factor",            round(v2.profit_factor, 3),    round(adp.profit_factor, 3))
    chk("sharpe_ratio",             round(v2.sharpe_ratio, 3),     round(adp.sharpe_ratio, 3))

    # Equity curve length (sanity check)
    chk("equity_curve length",      len(v2.equity_curve),           len(adp.equity_curve))

    # Summary
    print(f"\n{'='*70}")
    if failures:
        print(f"  ❌ FAILED: {len(failures)} mismatch(es): {', '.join(failures)}")
        sys.exit(1)
    else:
        print(f"  ✅ ALL {12} checks passed — adapter output matches engine_v2 exactly.")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    main()
