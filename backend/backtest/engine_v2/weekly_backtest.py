"""Weekly Amplitude Backtest — Engine V2 entry point.

Supports any symbol registered in coin_config.py (ETH, SOL, BNB, BTC ...).
Parameters are read from coin_config.py — no hardcoding needed here.

Usage:
    python -m backend.backtest.engine_v2.weekly_backtest --symbol ETHUSDT
    python -m backend.backtest.engine_v2.weekly_backtest --symbol BNBUSDT --start 2025-01-01
    python -m backend.backtest.engine_v2.weekly_backtest --symbol SOLUSDT --quiet
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from pathlib import Path

from backend.data.postgres import get_postgres_db

from .account import Account
from .coin_config import COIN_CONFIGS, get_config, resolve_strategy
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner
from .visualization import print_equity_curve


def _check_optimization_freshness(symbol: str, cfg) -> None:
    """Warn if coin_config params haven't been re-optimized in >60 days."""
    if not cfg.last_optimized:
        return
    try:
        last = date.fromisoformat(cfg.last_optimized)
        days_since = (date.today() - last).days
        if days_since > 60:
            print(f"\n⚠️  {symbol} 参数已 {days_since} 天未重优化（上次: {cfg.last_optimized}）")
            print(f"   建议运行:")
            print(f"   python -m backend.backtest.engine_v2.param_optimizer --symbol {symbol} --model {cfg.model} --strategy {cfg.strategy}")
    except ValueError:
        pass


def main() -> None:
    supported = sorted(COIN_CONFIGS.keys())  # all registered symbols

    parser = argparse.ArgumentParser(
        description="Weekly Amplitude Backtest — Engine V2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
Supported symbols (from coin_config.py): {", ".join(supported)}

Examples:
  python -m backend.backtest.engine_v2.weekly_backtest --symbol ETHUSDT
  python -m backend.backtest.engine_v2.weekly_backtest --symbol BNBUSDT --start 2025-01-01
  python -m backend.backtest.engine_v2.weekly_backtest --symbol BTCUSDT  # now uses ETH weekly engine
        """,
    )
    parser.add_argument("--symbol", default="ETHUSDT",
                        help=f"Trading pair. Supported: {', '.join(supported)}")
    parser.add_argument("--start", default="2025-11-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: now)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial capital (USD)")
    parser.add_argument("--consolidation", type=float, default=None,
                        help="Consolidation threshold %% (overrides coin_config default)")
    parser.add_argument("--cooling", type=int, default=None,
                        help="Cooling period hours (overrides coin_config default)")
    parser.add_argument("--output", "-o", default=None, help="Output directory (optional)")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress verbose output")
    parser.add_argument("--no-chart", action="store_true", help="Skip equity curve chart")
    args = parser.parse_args()

    symbol = args.symbol.upper()
    cfg = get_config(symbol)

    # Re-optimization freshness check
    _check_optimization_freshness(symbol, cfg)

    # CLI overrides take precedence over coin_config defaults
    effective_cooling       = args.cooling        if args.cooling        is not None else cfg.cooling_period_hours
    effective_consolidation = args.consolidation  if args.consolidation  is not None else cfg.consolidation_threshold
    effective_lookback      = getattr(cfg, "weekly_lookback_days", 7)  # from coins.json

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else datetime.now(tz=timezone.utc)
    )

    # Build strategy with effective params
    from dataclasses import replace
    cfg_effective = replace(cfg,
        cooling_period_hours=effective_cooling,
        consolidation_threshold=effective_consolidation,
    )
    strategy = resolve_strategy(cfg_effective, symbol=symbol)

    print("=" * 60)
    print(f"  Engine V2 — {symbol} Amplitude Backtest")
    print("=" * 60)
    print(f"  Symbol    : {symbol}")
    print(f"  Model     : {cfg.model}  /  Strategy: {cfg.strategy}")
    print(f"  Period    : {start.date()} → {end.date()}")
    print(f"  Capital   : ${args.capital:,.2f}")
    print(f"  Consolid. : {effective_consolidation:.1f}%")
    print(f"  Cooling   : {effective_cooling}h")
    print(f"  Lookback  : {effective_lookback}d")
    print(f"  Fees      : commission={cfg.commission_rate*100:.2f}%  slippage={cfg.slippage_pct*100:.2f}% (per side)")
    if cfg.note:
        print(f"  Note      : {cfg.note}")
    print("=" * 60)

    db = get_postgres_db()
    db.connect()
    feed      = DataFeed(db)
    execution = Execution(feed, strategy, symbol)
    account   = Account(
        args.capital, strategy,
        commission_rate=cfg.commission_rate,
        slippage_pct=cfg.slippage_pct,
    )
    runner    = Runner(
        feed=feed,
        strategy=strategy,
        execution=execution,
        account=account,
        verbose=not args.quiet,
        cooling_period_hours=effective_cooling,
        consolidation_threshold=effective_consolidation,
        weekly_lookback_days=effective_lookback,
    )

    result = runner.run(symbol, start, end, model=cfg.model)

    if result.total_signals > 0:
        csv_prefix = f"{symbol.lower().replace('usdt', '')}_amplitude_v2"
        out_path = Path(args.output) if args.output else Path("reports")
        csv_path = runner.export_csv(result, output_dir=out_path, prefix=csv_prefix)
        print(f"\n📁 Report saved: {csv_path}")

        # Equity curve visualization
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

