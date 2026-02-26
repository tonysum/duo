"""Hourly Amplitude Backtest — Engine V2 entry point.

Replicates solr1.py's logic exactly using a 72h rolling window of 1h candles
for swing detection and level determination.

Key difference from weekly_backtest:
    weekly: uses 7-day daily candle high/low for level
    hourly: uses 72h rolling 1h candle window (solr1 replication)

Usage:
    python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT
    python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT --start 2025-11-01
    python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT --lookback 48 --quiet
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from backend.data.postgres import get_postgres_db

from .account import Account
from .coin_config import COIN_CONFIGS, get_config, resolve_strategy
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner
from .strategies import AmplitudeStrategy, load_levels
from .visualization import print_equity_curve


def main() -> None:
    supported = sorted(COIN_CONFIGS.keys())

    parser = argparse.ArgumentParser(
        description="Hourly Amplitude Backtest (solr1 replication) — Engine V2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
Supported symbols (from coin_config.py): {", ".join(supported)}

Examples:
  python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT
  python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT --start 2025-11-01
  python -m backend.backtest.engine_v2.hourly_backtest --symbol SOLUSDT --lookback 48
        """,
    )
    parser.add_argument("--symbol", default="SOLUSDT",
                        help=f"Trading pair. Supported: {', '.join(supported)}")
    parser.add_argument("--start", default="2025-11-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: now)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial capital (USD)")
    parser.add_argument("--consolidation", type=float, default=None,
                        help="Consolidation threshold %% (default: 2.2 to match solr1)")
    parser.add_argument("--cooling", type=int, default=None,
                        help="Cooling period hours (default: 10 to match solr1)")
    parser.add_argument("--lookback", type=int, default=72,
                        help="Hourly lookback window size (default: 72h, matches solr1)")
    parser.add_argument("--levels", default=None,
                        help="Amplitude levels group: btc / eth / sol (default: from coin_config)")
    parser.add_argument("--output", "-o", default=None, help="Output directory")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress verbose output")
    parser.add_argument("--no-chart", action="store_true", help="Skip equity curve chart")
    args = parser.parse_args()

    symbol = args.symbol.upper()
    cfg = get_config(symbol)

    # solr1 defaults — override coin_config values for exact hourly replication
    SOLR1_COOLING       = 10
    SOLR1_CONSOLIDATION = 2.2
    SOLR1_CYCLE_DAYS    = 72   # solr1 uses 72-day monitoring timeout
    effective_cooling       = args.cooling       if args.cooling       is not None else SOLR1_COOLING
    effective_consolidation = args.consolidation if args.consolidation is not None else SOLR1_CONSOLIDATION
    effective_lookback      = args.lookback   # hourly window (default 72)
    # Default to solr1_original levels for exact replication; override with --levels
    levels_group            = args.levels or "solr1_original"

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else datetime.now(tz=timezone.utc)
    )

    # Build hourly strategy (force model="hourly")
    levels = load_levels(levels_group)
    strategy = AmplitudeStrategy(
        model="hourly",
        levels=levels,
        cooling_period_hours=effective_cooling,
        consolidation_threshold=effective_consolidation,
        consolidation_hours=cfg.consolidation_hours,
        cycle_days=SOLR1_CYCLE_DAYS,
        hourly_lookback=effective_lookback,
    )

    print("=" * 60)
    print(f"  Engine V2 — {symbol} Hourly Amplitude Backtest (solr1 mode)")
    print("=" * 60)
    print(f"  Symbol    : {symbol}")
    print(f"  Model     : hourly  (72h rolling window)")
    print(f"  Levels    : {levels_group}")
    print(f"  Period    : {start.date()} → {end.date()}")
    print(f"  Capital   : ${args.capital:,.2f}")
    print(f"  Consolid. : {effective_consolidation:.1f}%")
    print(f"  Cooling   : {effective_cooling}h")
    print(f"  Cycle     : {SOLR1_CYCLE_DAYS}d  (monitoring timeout)")
    print(f"  Lookback  : {effective_lookback}h  (solr1 default = 72h)")
    print(f"  Fees      : 0% (solr1 has no fee model)")
    print("=" * 60)

    db = get_postgres_db()
    db.connect()
    feed      = DataFeed(db)
    execution = Execution(feed, strategy, symbol)
    account   = Account(
        args.capital, strategy,
        commission_rate=0.0,       # solr1 has no fee model
        slippage_pct=0.0,          # solr1 has no slippage
    )
    runner = Runner(
        feed=feed,
        strategy=strategy,
        execution=execution,
        account=account,
        verbose=not args.quiet,
        cooling_period_hours=effective_cooling,
        consolidation_threshold=effective_consolidation,
        max_holding_hours=26,
    )

    result = runner.run(symbol, start, end, model="hourly")

    if result.total_signals > 0:
        csv_prefix = f"{symbol.lower().replace('usdt', '')}_amplitude_hourly"
        out_path = Path(args.output) if args.output else Path("reports")
        csv_path = runner.export_csv(result, output_dir=out_path, prefix=csv_prefix)
        print(f"\n📁 Report saved: {csv_path}")

        if not args.no_chart and result.equity_curve:
            print_equity_curve(
                equity_curve=result.equity_curve,
                initial_capital=result.initial_capital,
                symbol=symbol,
            )
    else:
        print("\n⚠️  No signals generated.")

    db.close()


if __name__ == "__main__":
    main()
