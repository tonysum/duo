"""Multi-symbol Hourly Amplitude Backtest — DSX 三币同仓模式.

Reuses engine_v2 PortfolioRunner with hourly model (72h rolling window)
and DSX-specific amplitude levels. Equivalent to dsx.py but using the
engine_v2 infrastructure.

Usage:
    python -m backend.backtest.engine_v2.multi_hourly_backtest
    python -m backend.backtest.engine_v2.multi_hourly_backtest --symbols SOLUSDT DOGEUSDT XRPUSDT
    python -m backend.backtest.engine_v2.multi_hourly_backtest --start 2025-11-01 --capital 10000
    python -m backend.backtest.engine_v2.multi_hourly_backtest --start 2026-01-01 --quiet
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from .coin_config import CoinConfig
from .portfolio_backtest import PortfolioRunner
from .visualization import print_equity_curve


# ---------------------------------------------------------------------------
# DSX defaults — match dsx.py exactly
# ---------------------------------------------------------------------------

DEFAULT_SYMBOLS     = ["SOLUSDT", "DOGEUSDT", "XRPUSDT"]
DSX_COOLING         = 10     # 冷却期 10 小时
DSX_CONSOLIDATION   = 2.4    # 盘整阈值 2.4%
DSX_CYCLE_DAYS      = 72     # 72 天监控超时
DSX_MAX_HOLDING     = 26     # 最大持仓 26 小时
DSX_MAX_POSITIONS   = 3      # 最大同时持仓 3 个
DSX_PER_POSITION    = 0.20   # 每仓 20% 资金
DSX_LEVELS_TEMPLATE = "dsx"  # coins.json 中的级别模板


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Multi-symbol Hourly Amplitude Backtest (DSX 三币同仓)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""\
默认币种: {", ".join(DEFAULT_SYMBOLS)}

示例:
  # 默认三币（SOL/DOGE/XRP），从 2025-11-01 开始
  python -m backend.backtest.engine_v2.multi_hourly_backtest

  # 自定义币种
  python -m backend.backtest.engine_v2.multi_hourly_backtest --symbols SOLUSDT ETHUSDT BTCUSDT

  # 自定义参数
  python -m backend.backtest.engine_v2.multi_hourly_backtest --start 2026-01-01 --capital 20000 --cooling 12
        """,
    )
    parser.add_argument(
        "--symbols", nargs="+", default=DEFAULT_SYMBOLS,
        help=f"交易对列表 (默认: {' '.join(DEFAULT_SYMBOLS)})",
    )
    parser.add_argument("--start", default="2025-11-01", help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="结束日期 YYYY-MM-DD (默认: 现在)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="初始资金 (USD)")
    parser.add_argument("--max-positions", type=int, default=DSX_MAX_POSITIONS,
                        help=f"最大同时持仓 (默认: {DSX_MAX_POSITIONS})")
    parser.add_argument("--cooling", type=int, default=DSX_COOLING,
                        help=f"冷却期 小时 (默认: {DSX_COOLING})")
    parser.add_argument("--consolidation", type=float, default=DSX_CONSOLIDATION,
                        help=f"盘整阈值 %% (默认: {DSX_CONSOLIDATION})")
    parser.add_argument("--levels", default=DSX_LEVELS_TEMPLATE,
                        help=f"振幅级别模板 (默认: {DSX_LEVELS_TEMPLATE})")
    parser.add_argument("--output", "-o", default=None, help="输出目录")
    parser.add_argument("--quiet", "-q", action="store_true", help="静默模式")
    parser.add_argument("--no-chart", action="store_true", help="不显示权益曲线")
    args = parser.parse_args()

    symbols = [s.upper() for s in args.symbols]
    tz = timezone.utc
    start = datetime.fromisoformat(args.start).replace(tzinfo=tz)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=tz)
        if args.end
        else datetime.now(tz=tz)
    )

    # Build CoinConfig overrides — all symbols use the same DSX config
    cfg_overrides = {}
    for sym in symbols:
        cfg_overrides[sym] = CoinConfig(
            model="dsx",
            strategy="dsx",
            cooling_period_hours=args.cooling,
            consolidation_threshold=args.consolidation,
            cycle_days=DSX_CYCLE_DAYS,
            amplitude_levels=args.levels,
            commission_rate=0.0,    # DSX 无手续费模型
            slippage_pct=0.0,       # DSX 无滑点
        )

    # Print header
    if not args.quiet:
        print("=" * 60)
        print(f"  Engine V2 — Multi-symbol Hourly Backtest (DSX 三币同仓)")
        print("=" * 60)
        print(f"  Symbols   : {', '.join(symbols)}")
        print(f"  Model     : hourly (72h rolling window)")
        print(f"  Levels    : {args.levels}")
        print(f"  Period    : {start.date()} → {end.date()}")
        print(f"  Capital   : ${args.capital:,.2f}")
        print(f"  MaxPos    : {args.max_positions}")
        print(f"  PerPos    : {DSX_PER_POSITION*100:.0f}%  (reinvest=True)")
        print(f"  Cooling   : {args.cooling}h")
        print(f"  Consolid. : {args.consolidation:.1f}%")
        print(f"  Cycle     : {DSX_CYCLE_DAYS}d  (monitoring timeout)")
        print(f"  MaxHold   : {DSX_MAX_HOLDING}h")
        print(f"  Fees      : 0% (DSX has no fee model)")
        print("=" * 60)

    # Run portfolio backtest
    runner = PortfolioRunner()
    result = runner.run(
        symbols=symbols,
        start=start,
        end=end,
        initial_capital=args.capital,
        max_positions=args.max_positions,
        per_position_pct=DSX_PER_POSITION,
        reinvest=True,
        max_per_symbol=1,
        cfg_overrides=cfg_overrides,
        verbose=not args.quiet,
        use_strategy_sizing=True,
        max_holding_hours=0,  # DSX has no holding time limit
        fixed_warmup_count=3,  # DSX: first 3 trades use fixed initial_capital
    )

    # Print summary and export CSV
    result.print_summary()

    out_dir = args.output or "reports"
    csv_path = result.export_csv(output_dir=out_dir, prefix="multi_hourly")
    print(f"\n📁 Report saved: {csv_path}")

    if not args.no_chart and result.equity_curve:
        print_equity_curve(
            equity_curve=result.equity_curve,
            initial_capital=result.initial_capital,
            symbol=" / ".join(symbols),
        )


if __name__ == "__main__":
    main()
