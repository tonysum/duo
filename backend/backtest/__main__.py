"""Unified CLI entry point for the backtest platform.

Usage
-----
::

    # Run a single backtest
    python -m backend.backtest run \\
        --strategy MACross --symbol ETHUSDT \\
        --start 2025-01-01 --end 2026-01-01

    # Portfolio backtest (multiple symbols, shared capital)
    python -m backend.backtest run \\
        --strategy MACross \\
        --symbols ETHUSDT,BTCUSDT,SOLUSDT \\
        --start 2025-01-01 --end 2026-01-01

    # Grid search optimiser
    python -m backend.backtest opt \\
        --strategy Amplitude --symbol ETHUSDT \\
        --start 2025-01-01 --end 2025-09-30

    python -m backend.backtest opt \\
        --strategy Amplitude --symbol ETHUSDT \\
        --train-start 2025-01-01 --train-end 2025-09-30 \\
        --test-start  2025-10-01 --test-end  2025-12-31 \\
        --mode walkforward

    # Verify amplitude adapter matches engine_v2
    python -m backend.backtest verify \\
        --symbol ETHUSDT --start 2025-01-01 --end 2026-01-01

    # List registered strategies
    python -m backend.backtest list
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

_tz = timezone.utc


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=_tz)


# ---------------------------------------------------------------------------
# Sub-command handlers
# ---------------------------------------------------------------------------

def cmd_list(args) -> None:
    from backend.backtest.core.registry import StrategyRegistry
    names = StrategyRegistry.list_names()
    print(f"\nRegistered strategies ({len(names)}):")
    for n in names:
        cls = StrategyRegistry.get(n)
        ps  = cls.param_space()
        print(f"  • {n:<20}  params: {list(ps.keys()) if ps else '—'}")
    print()


def cmd_run(args) -> None:
    from backend.backtest.core.account import Account
    from backend.backtest.brokers import OHLCBroker

    symbols = [s.strip().upper() for s in args.symbols.split(",")]
    start   = _dt(args.start)
    end     = _dt(args.end)

    # ── Amplitude: use native strategy with per-symbol params from coins.json ──
    if args.strategy == "Amplitude":
        from backend.backtest.strategies.amplitude_strategy import AmplitudeStrategy
        from backend.backtest.brokers.fivemin_broker import FiveMinBroker
        from backend.backtest.feeds.postgres_feed import PostgresDataFeed
        from backend.backtest.core.engine import BacktestEngine

        feed   = PostgresDataFeed()
        broker = FiveMinBroker(feed_5m=feed)
        results = {}

        print(f"\n{'='*60}")
        print(f"  Amplitude backtest — {len(symbols)} symbol(s)")
        print(f"  Period: {start.date()} → {end.date()}")
        print(f"{'='*60}\n")

        for sym in symbols:
            strategy = AmplitudeStrategy.from_coin_config(sym)
            print(f"  {sym}  cooling={strategy.cooling_period_hours}h  "
                  f"consol={strategy.consolidation_threshold}%  "
                  f"lookback={strategy.weekly_lookback_days}d")
            try:
                account = Account(args.capital,
                                  commission_rate=0.0005,
                                  slippage_pct=0.0005)
                r = BacktestEngine(
                    feed=feed, strategy=strategy, broker=broker,
                    account=account, timeframe=args.timeframe,
                ).run(sym, start, end)
                results[sym] = r
                print(f"    → ret={r.total_return_pct:+.2f}%  "
                      f"trades={r.active_trades}  WR={r.win_rate_pct:.0f}%  "
                      f"MaxDD={r.max_drawdown_pct:.1f}%")
            except Exception as e:
                print(f"    ⚠ ERROR: {e}")

        if len(results) > 1:
            print(f"\n{'='*60}")
            print(f"  {'Symbol':<12}  {'Ret%':>8}  {'Trades':>6}  {'WR%':>5}  {'MaxDD%':>7}")
            print(f"  {'-'*50}")
            for sym, r in results.items():
                print(f"  {sym:<12}  {r.total_return_pct:>+8.2f}%  "
                      f"{r.active_trades:>6}  {r.win_rate_pct:>5.0f}%  "
                      f"{r.max_drawdown_pct:>6.1f}%")
                if not args.no_csv:
                    csv_path = args.out or _default_csv_path(args.strategy, sym, args.start, args.end)
                    r.save_csv(csv_path)
            print(f"{'='*60}\n")
        else:
            # Single symbol: print full detailed report
            r = list(results.values())[0]
            print(r.summary())
            if args.trades:
                r.print_trades()
            if not args.no_csv:
                csv_path = args.out or _default_csv_path(args.strategy, symbols[0], args.start, args.end)
                r.save_csv(csv_path)
        return

    # ── Generic Strategy path ──────────────────────────────────────────
    from backend.backtest.core.registry import StrategyRegistry
    from backend.backtest.feeds.postgres_feed import PostgresDataFeed

    cls      = StrategyRegistry.get(args.strategy)
    strategy = cls()
    broker   = OHLCBroker()
    account  = Account(initial_capital=args.capital,
                       commission_rate=0.0005,
                       slippage_pct=0.0005)
    feed     = PostgresDataFeed()

    if len(symbols) == 1:
        from backend.backtest.core.engine import BacktestEngine
        result = BacktestEngine(
            feed=feed, strategy=strategy, broker=broker,
            account=account, timeframe=args.timeframe,
        ).run(symbols[0], start, end)
        print(result.summary())
        if args.trades:
            result.print_trades()
        if not args.no_csv:
            csv_path = args.out or _default_csv_path(args.strategy, symbols[0], args.start, args.end)
            result.save_csv(csv_path)
    else:
        from backend.backtest.core.portfolio_engine import PortfolioEngine
        PortfolioEngine(
            feed=feed, strategy=strategy, broker=broker,
            account=account, symbols=symbols,
            timeframe=args.timeframe, verbose=args.verbose,
        ).run(start, end)



def cmd_opt(args) -> None:
    """Delegate to optimizer_demo."""
    from backend.backtest.scripts import optimizer_demo
    # Patch sys.argv so optimizer_demo's argparse sees the right args
    sys.argv = ["optimizer_demo", "--strategy", args.strategy,
                "--symbol", args.symbol, "--mode", args.mode,
                "--capital", str(args.capital),
                "--top-n", str(args.top_n)]
    if args.start:      sys.argv += ["--start",       args.start]
    if args.end:        sys.argv += ["--end",         args.end]
    if args.train_start: sys.argv += ["--train-start", args.train_start]
    if args.train_end:  sys.argv += ["--train-end",   args.train_end]
    if args.test_start: sys.argv += ["--test-start",  args.test_start]
    if args.test_end:   sys.argv += ["--test-end",    args.test_end]
    if args.out:        sys.argv += ["--out",         args.out]
    if args.quiet:      sys.argv += ["--quiet"]
    optimizer_demo.main()


def cmd_verify(args) -> None:
    from backend.backtest.scripts import verify_consistency
    import sys as _sys
    _sys.argv = ["verify_consistency",
                 "--symbol", args.symbol,
                 "--start",  args.start,
                 "--end",    args.end]
    verify_consistency.main()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m backend.backtest",
        description="Backtest Platform — unified CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # ── list ──────────────────────────────────────────────────────────
    sub.add_parser("list", help="List registered strategies")

    # ── run ───────────────────────────────────────────────────────────
    run_p = sub.add_parser("run", help="Run a single or portfolio backtest")
    run_p.add_argument("--strategy", required=True,
                       help="Registered strategy name (e.g. MACross)")
    run_p.add_argument("--symbol",  default="ETHUSDT",
                       help="Single symbol (use --symbols for multi)")
    run_p.add_argument("--symbols", default=None,
                       help="Comma-separated symbols for portfolio mode")
    run_p.add_argument("--start",   default="2025-01-01")
    run_p.add_argument("--end",     default=None)
    run_p.add_argument("--capital", type=float, default=10_000.0)
    run_p.add_argument("--timeframe", default="1h")
    run_p.add_argument("--verbose", action="store_true")
    run_p.add_argument("--trades",  action="store_true",
                       help="Print per-trade detail after summary")
    run_p.add_argument("--out",     default=None, metavar="PATH",
                       help="Override CSV path (default: reports/{strategy}_{symbol}_{start}_{end}.csv)")
    run_p.add_argument("--no-csv",  dest="no_csv", action="store_true",
                       help="Skip CSV export entirely")

    # ── opt ───────────────────────────────────────────────────────────
    opt_p = sub.add_parser("opt", help="Run grid search or walk-forward optimiser")
    opt_p.add_argument("--strategy",     required=True)
    opt_p.add_argument("--symbol",       default="ETHUSDT")
    opt_p.add_argument("--mode",         choices=["grid", "walkforward"], default="grid")
    opt_p.add_argument("--start",        default=None)
    opt_p.add_argument("--end",          default=None)
    opt_p.add_argument("--train-start",  dest="train_start", default=None)
    opt_p.add_argument("--train-end",    dest="train_end",   default=None)
    opt_p.add_argument("--test-start",   dest="test_start",  default=None)
    opt_p.add_argument("--test-end",     dest="test_end",    default=None)
    opt_p.add_argument("--top-n",        type=int, default=10)
    opt_p.add_argument("--capital",      type=float, default=10_000.0)
    opt_p.add_argument("--out",          default=None)
    opt_p.add_argument("--quiet",        action="store_true")

    # ── verify ────────────────────────────────────────────────────────
    ver_p = sub.add_parser("verify", help="Verify amplitude adapter matches engine_v2")
    ver_p.add_argument("--symbol",  default="ETHUSDT")
    ver_p.add_argument("--start",   default="2025-01-01")
    ver_p.add_argument("--end",     default="2026-01-01")

    args = parser.parse_args()

    dispatch = {
        "list":   cmd_list,
        "run":    lambda a: cmd_run(_patch_run(a)),
        "opt":    cmd_opt,
        "verify": cmd_verify,
    }
    dispatch[args.cmd](args)


def _patch_run(args):
    """Merge --symbol into --symbols for the run command."""
    if args.symbols is None:
        args.symbols = args.symbol
    if args.end is None:
        from datetime import datetime, timezone
        args.end = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    return args


def _default_csv_path(strategy: str, symbol: str, start: str, end: str) -> str:
    """Build default CSV output path: reports/{strategy}_{symbol}_{start}_{end}.csv

    __file__ is backend/backtest/__main__.py → ../../ → duo/ (project root)
    """
    import os
    root = os.path.join(os.path.dirname(__file__), "..", "..", "reports")
    fname = f"{strategy}_{symbol}_{start}_{end}.csv"
    return os.path.normpath(os.path.join(root, fname))




if __name__ == "__main__":
    main()
