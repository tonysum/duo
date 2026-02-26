"""bulk_walk_forward.py — Run Walk-Forward optimization for multiple symbols.

For each symbol in coin_config (or a user-specified subset), run a full
train→test walk-forward cycle and summarize the best parameters.

Usage:
    # All registered symbols
    python -m backend.backtest.engine_v2.bulk_walk_forward

    # Specific symbols + auto-write results to coins.json
    python -m backend.backtest.engine_v2.bulk_walk_forward \\
        --symbols ETHUSDT BNBUSDT SOLUSDT --update

    # With custom parameter ranges
    python -m backend.backtest.engine_v2.bulk_walk_forward \\
        --symbols ETHUSDT SOLUSDT \\
        --cooling 5 10 20 --consolidation 1.0 1.5 2.0 --lookback 5 7 10 14 \\
        --update
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .coin_config import COIN_CONFIGS, CoinConfig
from .walk_forward import run_walk_forward, WalkForwardResult


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------

@dataclass
class BulkWFRow:
    symbol: str
    cooling_h: int
    consolidation_pct: float
    lookback_days: int
    train_ret: float
    train_wr: float
    train_rank: int
    test_ret: float
    test_wr: float
    test_rank: int
    combo_score: float
    elapsed_s: float
    error: str = ""


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def run_bulk_walk_forward(
    symbols: list[str],
    train_start: str,
    train_end: str,
    test_start: str,
    test_end: Optional[str] = None,
    cooling_values: Optional[list[int]] = None,
    consolidation_values: Optional[list[float]] = None,
    lookback_values: Optional[list[int]] = None,
    top_n: int = 5,
    initial_capital: float = 10_000.0,
) -> list[BulkWFRow]:
    rows: list[BulkWFRow] = []
    total = len(symbols)

    print(f"\n{'='*70}")
    print(f"  🔄 Bulk Walk-Forward  —  {total} 个币种")
    print(f"  Train : {train_start} ~ {train_end}")
    print(f"  Test  : {test_start} ~ {test_end or '今天'}")
    print(f"{'='*70}\n")

    for idx, symbol in enumerate(symbols, 1):
        print(f"\n[{idx}/{total}] ━━━ {symbol} ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        t0 = time.perf_counter()
        try:
            wfr: WalkForwardResult = run_walk_forward(
                symbol=symbol,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
                cooling_values=cooling_values,
                consolidation_values=consolidation_values,
                lookback_values=lookback_values,
                top_n=top_n,
                initial_capital=initial_capital,
            )
            elapsed = time.perf_counter() - t0

            if wfr.best:
                b = wfr.best
                rows.append(BulkWFRow(
                    symbol=symbol,
                    cooling_h=b.cooling_h,
                    consolidation_pct=b.consolidation_pct,
                    lookback_days=b.lookback_days,
                    train_ret=b.train_ret,
                    train_wr=b.train_wr,
                    train_rank=b.train_rank,
                    test_ret=b.test_ret,
                    test_wr=b.test_wr,
                    test_rank=b.test_rank,
                    combo_score=b.combo_score,
                    elapsed_s=elapsed,
                ))
            else:
                rows.append(BulkWFRow(
                    symbol=symbol,
                    cooling_h=0, consolidation_pct=0, lookback_days=0,
                    train_ret=0, train_wr=0, train_rank=0,
                    test_ret=0, test_wr=0, test_rank=0,
                    combo_score=999, elapsed_s=time.perf_counter() - t0,
                    error="no valid candidates",
                ))

        except Exception as e:
            elapsed = time.perf_counter() - t0
            print(f"  ❌ {symbol}: {e}")
            rows.append(BulkWFRow(
                symbol=symbol,
                cooling_h=0, consolidation_pct=0, lookback_days=0,
                train_ret=0, train_wr=0, train_rank=0,
                test_ret=0, test_wr=0, test_rank=0,
                combo_score=999, elapsed_s=elapsed,
                error=str(e),
            ))

    return rows


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def _print_summary(rows: list[BulkWFRow]) -> None:
    ok = [r for r in rows if not r.error]
    err = [r for r in rows if r.error]

    # Sort by test return descending
    ok.sort(key=lambda r: r.test_ret, reverse=True)

    print(f"\n\n{'='*90}")
    print(f"  📊 汇总 — {len(ok)} 个币种成功  /  {len(err)} 个失败")
    print(f"{'='*90}")
    header = (
        f"  {'Symbol':<12}  {'Cool':>4}  {'Cons':>5}  {'Look':>4}  "
        f"{'Tr-Ret%':>8}  {'Tr-WR':>6}  "
        f"{'Te-Ret%':>8}  {'Te-WR':>6}  "
        f"{'Combo':>6}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    for r in ok:
        print(
            f"  {r.symbol:<12}  {r.cooling_h:>4}h  {r.consolidation_pct:>4.1f}%  {r.lookback_days:>3}d  "
            f"{r.train_ret:>+8.1f}%  {r.train_wr:>5.0f}%  "
            f"{r.test_ret:>+8.1f}%  {r.test_wr:>5.0f}%  "
            f"{r.combo_score:>6.1f}"
        )
    if err:
        print(f"\n  失败: {', '.join(r.symbol for r in err)}")


def _print_config_snippets(rows: list[BulkWFRow], today: str) -> None:
    ok = [r for r in rows if not r.error]
    if not ok:
        return

    print(f"\n\n{'='*70}")
    print("  📋 建议写入 coin_config.py 的参数（直接复制）")
    print(f"{'='*70}")
    for r in ok:
        orig = COIN_CONFIGS.get(r.symbol)
        model = orig.model if orig else "weekly"
        strategy = orig.strategy if orig else "eth"
        amp_levels = orig.amplitude_levels if orig else "eth"
        print(f"""
    # {r.symbol}
    "{r.symbol}": CoinConfig(
        model="{model}",
        strategy="{strategy}",
        cooling_period_hours={r.cooling_h},
        consolidation_threshold={r.consolidation_pct},
        weekly_lookback_days={r.lookback_days},
        amplitude_levels="{amp_levels}",
        note="WF {today}: cooling={r.cooling_h}h consol={r.consolidation_pct}% lookback={r.lookback_days}d (test{r.test_ret:+.0f}% WR={r.test_wr:.0f}%)",
        last_optimized="{today}",
    ),""")


def _save_csv(rows: list[BulkWFRow], out_dir: Path, ts: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"bulk_wf_{ts}.csv"
    fieldnames = [f.name for f in BulkWFRow.__dataclass_fields__.values()]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r.__dict__)
    print(f"\n📁 汇总 CSV 已保存: {path}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    all_symbols = list(COIN_CONFIGS.keys())

    parser = argparse.ArgumentParser(
        description="Amplitude 批量 Walk-Forward 优化",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
所有可用币种: {', '.join(all_symbols)}

示例:
  # 全量优化（所有注册币种）
  python -m backend.backtest.engine_v2.bulk_walk_forward

  # 指定币种
  python -m backend.backtest.engine_v2.bulk_walk_forward \\
      --symbols ETHUSDT BNBUSDT SOLUSDT

  # 自定义参数范围
  python -m backend.backtest.engine_v2.bulk_walk_forward \\
      --symbols ETHUSDT SOLUSDT \\
      --cooling 5 10 20 --consolidation 1.0 1.5 2.0 --lookback 5 7 10 14
        """,
    )
    parser.add_argument("--symbols", nargs="+", default=None,
                        help="指定币种（不填则优化所有注册币种）")
    parser.add_argument("--train-start", default="2025-01-01")
    parser.add_argument("--train-end",   default="2025-09-30")
    parser.add_argument("--test-start",  default="2025-10-01")
    parser.add_argument("--test-end",    default=None,
                        help="测试期结束 YYYY-MM-DD (默认: 今天)")
    parser.add_argument("--cooling", type=int, nargs="+", default=None,
                        help="冷却期候选值 (h)")
    parser.add_argument("--consolidation", type=float, nargs="+", default=None,
                        help="盘整阈值候选值 (%%)")
    parser.add_argument("--lookback", type=int, nargs="+", default=None,
                        help="周期回望天数候选值，例: --lookback 5 7 10 14")
    parser.add_argument("--top-n", type=int, default=5,
                        help="训练期 top-N 候选进入测试期 (默认 5)")
    parser.add_argument("--capital", type=float, default=10_000.0)
    parser.add_argument("--output-dir", default="reports",
                        help="CSV 输出目录 (默认: reports/)")
    parser.add_argument("--update", action="store_true",
                        help="将每个币种的最优参数自动写入 coins.json")
    args = parser.parse_args()

    symbols = [s.upper() for s in args.symbols] if args.symbols else all_symbols
    # Validate
    invalid = [s for s in symbols if s not in COIN_CONFIGS]
    if invalid:
        print(f"❌ 未注册的币种: {invalid}")
        sys.exit(1)

    t_total = time.perf_counter()
    rows = run_bulk_walk_forward(
        symbols=symbols,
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
    total_elapsed = time.perf_counter() - t_total

    today = datetime.now().strftime("%Y-%m-%d")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    _print_summary(rows)
    _save_csv(rows, Path(args.output_dir), ts)

    if args.update:
        from .coin_config import update_extra_json
        print(f"\n\n{'='*70}")
        print("  💾 写入 coins.json")
        print(f"{'='*70}")
        ok_rows = [r for r in rows if not r.error]
        for r in ok_rows:
            note = (
                f"WF {today}: cooling={r.cooling_h}h consol={r.consolidation_pct}% "
                f"lookback={r.lookback_days}d "
                f"(train{r.train_ret:+.0f}% WR={r.train_wr:.0f}%, "
                f"test{r.test_ret:+.0f}% WR={r.test_wr:.0f}%)"
            )
            update_extra_json(
                symbol=r.symbol,
                cooling_period_hours=r.cooling_h,
                consolidation_threshold=r.consolidation_pct,
                weekly_lookback_days=r.lookback_days,
                note=note,
                last_optimized=today,
            )
        print(f"\n✅ {len(ok_rows)} 个币种已更新")
    else:
        _print_config_snippets(rows, today)
        print("\n💡 使用 --update 直接将结果写入 coins.json")

    print(f"\n⏱️  总耗时: {total_elapsed/60:.1f} 分钟  ({len(symbols)} 个币种)")


if __name__ == "__main__":
    main()
