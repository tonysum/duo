"""BTC Amplitude Backtest — Engine V2 entry point.

Produces a CSV report with identical columns as the existing
amplitude_engine.py + generate_report() for side-by-side comparison.

Usage:
    python -m backend.backtest.engine_v2.btc_backtest \\
        --start 2025-11-01 --end 2026-02-01

    # Compare with original engine:
    python -m backend.backtest.amplitude_engine \\
        --symbol BTCUSDT --start 2025-11-01 --end 2026-02-01
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from backend.data.postgres import get_postgres_db
from .strategies import BTCAmplitudeStrategy, DEFAULT_AMPLITUDE_LEVELS, AmplitudeEngineConfig

from .account import Account
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner


def main() -> None:
    parser = argparse.ArgumentParser(
        description="BTC Amplitude Backtest — Engine V2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m backend.backtest.engine_v2.btc_backtest --start 2025-11-01
  python -m backend.backtest.engine_v2.btc_backtest --start 2025-11-01 --end 2026-02-01 --quiet
        """,
    )
    parser.add_argument("--start", default="2025-11-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: now)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial capital (USD)")
    parser.add_argument("--consolidation", type=float, default=1.3, help="Consolidation threshold %%")
    parser.add_argument("--cooling", type=int, default=10, help="Cooling period (hours)")
    parser.add_argument("--output", "-o", default=None, help="Output CSV path (optional)")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress verbose output")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else datetime.now(tz=timezone.utc)
    )

    print("=" * 60)
    print("  Engine V2 — BTC Amplitude Backtest")
    print("=" * 60)
    print(f"  Symbol    : BTCUSDT")
    print(f"  Period    : {start.date()} → {end.date()}")
    print(f"  Capital   : ${args.capital:,.2f}")
    print(f"  Consolid. : {args.consolidation:.1f}%")
    print(f"  Cooling   : {args.cooling}h")
    print("=" * 60)

    # Wire up modules
    db = get_postgres_db()
    db.connect()

    strategy = BTCAmplitudeStrategy(
        amplitude_levels=DEFAULT_AMPLITUDE_LEVELS,
        cooling_period_hours=args.cooling,
        consolidation_threshold=args.consolidation,
    )
    feed = DataFeed(db)
    execution = Execution(feed, strategy, "BTCUSDT")
    account = Account(args.capital, strategy)
    runner = Runner(
        feed=feed,
        strategy=strategy,
        execution=execution,
        account=account,
        verbose=not args.quiet,
        cooling_period_hours=args.cooling,
        consolidation_threshold=args.consolidation,
    )

    result = runner.run("BTCUSDT", start, end, model="daily")

    if result.total_signals > 0:
        out_path = (
            Path(args.output) if args.output
            else Path("reports")
        )
        csv_path = runner.export_csv(result, output_dir=out_path, prefix="btc_amplitude_v2")
        print(f"\n📁 Report saved: {csv_path}")
    else:
        print("\n⚠️  No signals generated.")

    db.close()


if __name__ == "__main__":
    main()
