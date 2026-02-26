"""Bulk Scan — run amplitude-v2 backtest on multiple symbols and rank results.

Filters out stablecoins and tokens without DB data automatically.

Usage:
    # Scan top-100 list with default ETH params (cooling=20h, consol=1.5%)
    python -m backend.backtest.engine_v2.bulk_scan

    # Custom date range
    python -m backend.backtest.engine_v2.bulk_scan --start 2025-01-01

    # Override params
    python -m backend.backtest.engine_v2.bulk_scan --cooling 24 --consolidation 1.2

    # ★ Use each coin's own optimized params from coins.json
    python -m backend.backtest.engine_v2.bulk_scan --use-coin-config --start 2025-10-01
    python -m backend.backtest.engine_v2.bulk_scan --use-coin-config --symbols ETHUSDT BNBUSDT SOLUSDT
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, replace as dc_replace
from datetime import datetime, timezone
from pathlib import Path

from backend.data.postgres import get_postgres_db
from .strategies import AmplitudeStrategy, load_levels

from .account import Account
from .coin_config import COIN_CONFIGS, resolve_strategy
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner


# ---------------------------------------------------------------------------
# ★  Top-100 by market cap — stablecoins / RWA / niche already removed
# ---------------------------------------------------------------------------

TOP100_SYMBOLS = [
    # Rank 1-10
    "BTCUSDT", "ETHUSDT", "XRPUSDT", "BNBUSDT", "SOLUSDT",
    "TRXUSDT", "DOGEUSDT", "BCHUSDT", "ADAUSDT",
    # 11-20
    "LINKUSDT", "LTCUSDT", "AVAXUSDT",
    "SHIBUSDT", "SUIUSDT", "TONUSDT", "XLMUSDT",
    # 21-30
    "AAVEUSDT", "DOTUSDT", "UNIUSDT", "MNTUSDT",
    # 31-40
    "TAOUSDT", "1000PEPEUSDT", "ETCUSDT", "NEARUSDT", "ONDOUSDT",
    "ICPUSDT", "ATOMUSDT", "POLUSDT",
    # 41-50
    "WLDUSDT", "ENAUSDT", "RENDERUSDT", "ARBUSDT", "FILUSDT",
    "APTUSDT", "VETUSDT",
    # 51-60
    "JUPUSDT", "SEIUSDT", "ALGOUSDT", "KASUSDT", "TRUMPUSDT",
    # 61-70
    "NEXOUSDT", "XMRUSDT", "ZECUSDT", "HYPEUSDT", "HTXUSDT",
    "QNTUSDT", "HBARUSDT",
    # 71-80
    "XDCUSDT", "CROUSDT", "FTTUSDT",
    # 81-90 (less common, may not have data)
    "FLRUSDT", "BONKUSDT", "EGLDUSDT",
]


@dataclass
class ScanResult:
    symbol: str
    signals: int
    active: int
    wins: int
    losses: int
    win_rate: float
    return_pct: float
    final_capital: float
    # -- extended metrics --
    profit_factor: float = 0.0
    rr_ratio: float = 0.0
    expectancy_pct: float = 0.0
    sharpe: float = 0.0
    max_consec_losses: int = 0
    long_wr_pct: float = 0.0
    short_wr_pct: float = 0.0
    trades_per_month: float = 0.0
    signal_conv_pct: float = 0.0
    error: str = ""


def _check_has_data(feed: DataFeed, symbol: str, start: datetime, end: datetime) -> bool:
    """Quick check: does this symbol have at least 100 1h candles?"""
    try:
        candles = feed.load_1h(symbol, start, end)
        return len(candles) >= 100
    except Exception:
        return False


def run_bulk_scan(
    symbols: list[str],
    start: datetime,
    end: datetime,
    cooling: int = 20,
    consolidation: float = 1.5,
    initial_capital: float = 10_000.0,
    min_active_trades: int = 3,
    per_coin_configs: bool = False,
    export_trades: bool = False,
) -> list[ScanResult]:
    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)

    results: list[ScanResult] = []
    total = len(symbols)
    skipped_no_data: list[str] = []
    completed = 0           # successful runs (for ETA)
    elapsed_sum = 0.0       # cumulative time of successful runs

    scan_start = time.perf_counter()

    print(f"\n{'='*65}")
    print(f"  Bulk Scan — {total} symbols")
    print(f"  Period: {start.date()} → {end.date()}")
    if per_coin_configs:
        print(f"  Params: ★ per-coin config from coins.json")
    else:
        print(f"  Params: cooling={cooling}h  consolidation={consolidation}%")
    print(f"  Strategy: AmplitudeStrategy (weekly model)")
    print(f"{'='*65}\n")

    for i, symbol in enumerate(symbols, 1):
        prefix = f"[{i:>2}/{total}] {symbol:<18}"

        # Quick data check
        if not _check_has_data(feed, symbol, start, end):
            print(f"{prefix} ⚠  no data — skipped")
            skipped_no_data.append(symbol)
            continue

        t0 = time.perf_counter()
        try:
            if per_coin_configs and symbol in COIN_CONFIGS:
                cfg = COIN_CONFIGS[symbol]
                strategy = resolve_strategy(cfg, symbol=symbol)
                coin_cooling = cfg.cooling_period_hours
                coin_consol  = cfg.consolidation_threshold
                model        = cfg.model
            else:
                strategy = AmplitudeStrategy(
                    model="weekly",
                    levels=load_levels("eth"),  # default template
                    cooling_period_hours=cooling,
                    consolidation_threshold=consolidation,
                )
                coin_cooling = cooling
                coin_consol  = consolidation
                model        = "weekly"
            execution = Execution(feed, strategy, symbol)
            account = Account(initial_capital, strategy)
            coin_lookback = getattr(cfg, "weekly_lookback_days", 7) if per_coin_configs and symbol in COIN_CONFIGS else 7
            runner = Runner(
                feed=feed,
                strategy=strategy,
                execution=execution,
                account=account,
                verbose=False,
                cooling_period_hours=coin_cooling,
                consolidation_threshold=coin_consol,
                weekly_lookback_days=coin_lookback,
            )
            result = runner.run(symbol, start, end, model=model)

            elapsed = time.perf_counter() - t0
            wr = result.win_rate * 100 if result.active_trades > 0 else 0.0
            ret = result.total_return_pct

            flag = ""
            if result.active_trades < min_active_trades:
                flag = " (low trades)"

            # Show per-coin params when in use-coin-config mode
            param_tag = ""
            if per_coin_configs and symbol in COIN_CONFIGS:
                cfg = COIN_CONFIGS[symbol]
                param_tag = f" [c={cfg.cooling_period_hours}h t={cfg.consolidation_threshold}%]"

            pf_str = f"{result.profit_factor:.2f}" if result.profit_factor < 99 else "∞"

            # ETA calculation
            completed += 1
            elapsed_sum += time.perf_counter() - t0
            avg_time = elapsed_sum / completed
            remaining = total - i - len(skipped_no_data)
            eta_str = f"  ETA ~{int(avg_time * remaining)}s" if remaining > 0 else ""

            print(f"{prefix} sig={result.total_signals:>4}  act={result.active_trades:>3}  "
                  f"W:{result.winning_trades}/L:{result.losing_trades}  "
                  f"WR:{wr:>5.1f}%  Ret:{ret:>+8.2f}%  "
                  f"PF:{pf_str:>5}  EV:{result.expectancy_pct:>+6.2f}%  "
                  f"Sharpe:{result.sharpe_ratio:>6.3f}  [{elapsed:.1f}s]{flag}{param_tag}{eta_str}")

            # Per-coin trade detail export
            if export_trades and result.active_trades > 0:
                trades_dir = Path("reports") / "trades"
                trade_csv = runner.export_csv(
                    result,
                    output_dir=trades_dir,
                    prefix=f"{symbol}_trades",
                )
                print(f"  {'':18}  📄 trades → {trade_csv}")

            results.append(ScanResult(
                symbol=symbol,
                signals=result.total_signals,
                active=result.active_trades,
                wins=result.winning_trades,
                losses=result.losing_trades,
                win_rate=result.win_rate,
                return_pct=result.total_return_pct,
                final_capital=result.final_capital,
                profit_factor=result.profit_factor,
                rr_ratio=result.rr_ratio,
                expectancy_pct=result.expectancy_pct,
                sharpe=result.sharpe_ratio,
                max_consec_losses=result.max_consecutive_losses,
                long_wr_pct=result.long_win_rate,
                short_wr_pct=result.short_win_rate,
                trades_per_month=result.trades_per_month,
                signal_conv_pct=result.signal_conversion_pct,
            ))

        except Exception as e:
            elapsed = time.perf_counter() - t0
            print(f"{prefix} ❌ {e!r} [{elapsed:.1f}s]")
            results.append(ScanResult(
                symbol=symbol, signals=0, active=0, wins=0, losses=0,
                win_rate=0.0, return_pct=0.0, final_capital=initial_capital,
                error=str(e),
            ))

    db.close()

    # Summary stats
    valid = [r for r in results if not r.error and r.active >= min_active_trades]
    print(f"\n{'='*80}")
    print(f"  🏆  Top Results (active_trades ≥ {min_active_trades}  |  ranked by return_pct)")
    print(f"  Period: {start.date()} → {end.date()}")
    print(f"{'='*80}")
    print(f"{'Rank':<5} {'Symbol':<16} {'Act':>4} {'W':>3} {'L':>3} {'WR%':>6} {'Ret%':>9} {'PF':>5} {'R:R':>5} {'EV%':>6} {'Sharpe':>6} {'MaxCL':>5} {'Capital':>12}")
    print("-" * 95)

    ranked = sorted(valid, key=lambda r: r.return_pct, reverse=True)
    for rank, r in enumerate(ranked, 1):
        pf_str = f"{r.profit_factor:.2f}" if r.profit_factor < 99 else "∞    "
        rr_str = f"{r.rr_ratio:.2f}"      if r.rr_ratio < 99      else "∞    "
        print(f"  {rank:>2}.  {r.symbol:<16} {r.active:>4} "
              f"{r.wins:>3} {r.losses:>3} {r.win_rate*100:>5.1f}% "
              f"{r.return_pct:>+8.2f}%  "
              f"{pf_str:>5}  {rr_str:>5}  {r.expectancy_pct:>+6.2f}  "
              f"{r.sharpe:>6.3f}  {r.max_consec_losses:>5}  "
              f"${r.final_capital:>11,.2f}")

    if skipped_no_data:
        print(f"\n  Skipped (no DB data): {', '.join(skipped_no_data)}")

    return results, start, end


def export_csv(
    results: list[ScanResult],
    output_dir: Path,
    prefix: str = "bulk_scan",
    start: datetime | None = None,
    end: datetime | None = None,
) -> Path:
    import csv
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    date_tag = ""
    if start and end:
        date_tag = f"_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}"
    path = output_dir / f"{prefix}{date_tag}_{ts}.csv"

    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "symbol", "signals", "active_trades", "wins", "losses",
            "win_rate_pct", "return_pct", "final_capital",
            "profit_factor", "rr_ratio", "expectancy_pct", "sharpe",
            "max_consec_losses", "long_wr_pct", "short_wr_pct",
            "trades_per_month", "signal_conv_pct", "error",
        ])
        for r in results:
            writer.writerow([
                r.symbol, r.signals, r.active, r.wins, r.losses,
                f"{r.win_rate*100:.1f}", f"{r.return_pct:.2f}",
                f"{r.final_capital:.2f}",
                f"{r.profit_factor:.3f}", f"{r.rr_ratio:.3f}",
                f"{r.expectancy_pct:.3f}", f"{r.sharpe:.3f}",
                r.max_consec_losses, f"{r.long_wr_pct:.1f}", f"{r.short_wr_pct:.1f}",
                f"{r.trades_per_month:.2f}", f"{r.signal_conv_pct:.1f}", r.error,
            ])
    return path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bulk amplitude-v2 scan — run on multiple symbols and rank by return",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 固定参数扫描 top-100
  python -m backend.backtest.engine_v2.bulk_scan --start 2025-10-01

  # 用 coins.json 中每个币自己的优化参数（仅 active:true 的币）
  python -m backend.backtest.engine_v2.bulk_scan --use-coin-config --start 2025-10-01

  # 跑 coins.json 中全部币种（包括 active:false）
  python -m backend.backtest.engine_v2.bulk_scan --use-coin-config --all --start 2025-10-01

  # 运行时导出每个币的详细交易 CSV（reports/trades/）
  python -m backend.backtest.engine_v2.bulk_scan --use-coin-config --trades --start 2025-10-01

  # 自定义币种列表
  python -m backend.backtest.engine_v2.bulk_scan --symbols ETHUSDT BNBUSDT --start 2025-10-01
        """,
    )
    parser.add_argument("--start", default="2025-01-01", help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: today)")
    parser.add_argument("--cooling", type=int, default=20, help="Cooling period hours")
    parser.add_argument("--consolidation", type=float, default=1.5, help="Consolidation threshold %%")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial capital USD")
    parser.add_argument("--min-trades", type=int, default=3, help="Min active trades to include in ranking")
    parser.add_argument("--symbols", nargs="+", default=None,
                        help="Custom symbol list (default: top-100 list)")
    parser.add_argument(
        "--use-coin-config", action="store_true",
        help="Use each coin's own optimized params from coins.json instead of global cooling/consolidation",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="With --use-coin-config: run ALL coins in coins.json (default: only active:true coins)",
    )
    parser.add_argument(
        "--trades", action="store_true",
        help="Export per-coin trade detail CSV to reports/trades/{SYMBOL}_trades_*.csv",
    )
    parser.add_argument("--no-csv", action="store_true", help="Skip CSV export")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else datetime.now(tz=timezone.utc)
    )

    if args.use_coin_config and args.symbols is None:
        import json as _json
        from pathlib import Path as _Path
        _extra_raw: dict = _json.loads((_Path(__file__).parent / "coins.json").read_text())
        if args.all:
            # All registered coins (excluding comment/example keys)
            symbols = [s for s in COIN_CONFIGS if not s.startswith("EXAMPLE")]
            print(f"  ★ --use-coin-config --all: running all {len(symbols)} coins from coins.json")
        else:
            # Only active:true coins
            symbols = [
                s.upper() for s, v in _extra_raw.items()
                if isinstance(v, dict) and v.get("active") is True
            ]
            if not symbols:
                print("  ⚠️  No coins with active:true found. Use --all to run all coins.")
                return
            print(f"  ★ --use-coin-config: {len(symbols)} active coin(s) (active:true). Use --all for all.")
    else:
        symbols = [s.upper() for s in args.symbols] if args.symbols else TOP100_SYMBOLS

    results, start, end = run_bulk_scan(
        symbols=symbols,
        start=start,
        end=end,
        cooling=args.cooling,
        consolidation=args.consolidation,
        initial_capital=args.capital,
        min_active_trades=args.min_trades,
        per_coin_configs=args.use_coin_config,
        export_trades=args.trades,
    )

    if not args.no_csv:
        prefix = "bulk_scan_coin_config" if args.use_coin_config else "bulk_scan_top100"
        csv_path = export_csv(results, Path("reports"), prefix=prefix, start=start, end=end)
        print(f"\n📁 CSV saved: {csv_path}")


if __name__ == "__main__":
    main()
