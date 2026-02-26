"""Parameter Optimizer — engine_v2 grid search for ETH / SOL weekly model.

Scans combinations of cooling_period_hours × consolidation_threshold and
ranks them by a composite score:
  Score = return% + WR_bonus + PF_bonus - DrawdownPenalty
    WR_bonus        : (win_rate - 50%) × 20
    PF_bonus        : min((PF - 1) × 5, 10)  [profit factor, capped at +10]
    DrawdownPenalty : max(0, (MaxDD - 60%)^1.5 × 0.3)  [kicks in above 60% MaxDD]

Usage:
    # ETH — full grid
    python -m backend.backtest.engine_v2.param_optimizer --symbol ETHUSDT

    # SOL — custom ranges
    python -m backend.backtest.engine_v2.param_optimizer \\
        --symbol SOLUSDT \\
        --cooling 5 10 15 20 \\
        --consolidation 1.5 2.0 2.5 3.0

    # ETH — start from a specific date, save to CSV
    python -m backend.backtest.engine_v2.param_optimizer \\
        --symbol ETHUSDT --start 2025-01-01 --output reports/eth_opt.csv
"""

from __future__ import annotations

import argparse
import csv
import itertools
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from backend.data.postgres import get_postgres_db

from .coin_config import COIN_CONFIGS, get_config, resolve_strategy, CoinConfig
from .account import Account
from .data_feed import DataFeed
from .execution import Execution
from .runner import Runner, RunResult


# All registered symbols (grid search supports any symbol with valid DB data)
_ALL_SYMBOLS = sorted(COIN_CONFIGS.keys())


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def score(result: RunResult) -> float:
    """Composite score that balances return, win-rate, drawdown and profit factor.

    Formula:
        score = return_pct + wr_bonus + pf_bonus - dd_penalty

    Components:
        wr_bonus   : +10 pts per WR% point above 50%  (same as before)
        pf_bonus   : Profit Factor above 1.0 adds up to +10 pts (capped)
        dd_penalty : MaxDD above 60% is penalised quadratically — a MaxDD of
                     80% costs ~40 pts, 90% costs ~60 pts.  Below 60% = 0.

    Penalises runs with < 3 active trades to avoid cherry-picking.
    """
    if result.active_trades < 3:
        return -999.0

    win_rate = result.win_rate  # 0.0 – 1.0
    wr_bonus = (win_rate - 0.5) * 20.0

    # Profit-factor bonus: each unit above 1.0 adds 5 pts, capped at +10
    pf = result.profit_factor if result.profit_factor < 99 else 10.0
    pf_bonus = min((pf - 1.0) * 5.0, 10.0) if pf > 1.0 else 0.0

    # MaxDD penalty: quadratic above 60% threshold
    dd = result.max_drawdown_pct          # 0 – 100
    dd_threshold = 60.0
    dd_excess = dd - dd_threshold
    dd_penalty = (dd_excess ** 1.5 * 0.3) if dd_excess > 0 else 0.0

    return result.total_return_pct + wr_bonus + pf_bonus - dd_penalty


# ---------------------------------------------------------------------------
# Single run helper (re-uses shared DataFeed/db connection)
# ---------------------------------------------------------------------------

def _single_run(
    symbol: str,
    cfg: CoinConfig,
    cooling: int,
    consolidation: float,
    start: datetime,
    end: datetime,
    feed: DataFeed,
    initial_capital: float = 10_000.0,
    lookback_days: int = 7,
) -> RunResult:
    from dataclasses import replace
    cfg_eff = replace(cfg,
        cooling_period_hours=cooling,
        consolidation_threshold=consolidation,
        weekly_lookback_days=lookback_days,
    )
    strategy = resolve_strategy(cfg_eff)
    execution = Execution(feed, strategy, symbol)
    account = Account(
        initial_capital, strategy,
        commission_rate=cfg.commission_rate,
        slippage_pct=cfg.slippage_pct,
    )
    runner = Runner(
        feed=feed,
        strategy=strategy,
        execution=execution,
        account=account,
        verbose=False,
        cooling_period_hours=cooling,
        consolidation_threshold=consolidation,
        weekly_lookback_days=lookback_days,
    )
    return runner.run(symbol, start, end, model=cfg.model)



# ---------------------------------------------------------------------------
# Grid search
# ---------------------------------------------------------------------------

def run_grid_search(
    symbol: str,
    cooling_values: list[int],
    consolidation_values: list[float],
    start: datetime,
    end: datetime,
    initial_capital: float = 10_000.0,
    cfg_override: "CoinConfig | None" = None,
    lookback_values: "list[int] | None" = None,
) -> list[dict]:
    cfg = cfg_override if cfg_override is not None else get_config(symbol)

    # Only sweep lookback for weekly model; BTC model doesn't use it
    if lookback_values is None:
        lookback_values = [5, 7, 10, 14] if cfg.model == "weekly" else [cfg.weekly_lookback_days]

    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)

    combos = list(itertools.product(cooling_values, consolidation_values, lookback_values))
    total = len(combos)
    results: list[dict] = []

    print(f"\n{'='*60}")
    print(f"  {symbol} 参数优化 — {total} 组合")
    print(f"  区间: {start.date()} → {end.date()}")
    print(f"  冷却期: {cooling_values}")
    print(f"  盘整阈值: {consolidation_values}")
    print(f"  周期回望: {lookback_values} 天")
    print(f"{'='*60}\n")

    for i, (cooling, consolidation, lookback) in enumerate(combos, 1):
        t0 = time.perf_counter()
        try:
            result = _single_run(
                symbol, cfg, cooling, consolidation,
                start, end, feed, initial_capital,
                lookback_days=lookback,
            )
        except Exception as e:
            print(f"  [{i:3d}/{total}] cooling={cooling:2d}h  consol={consolidation:.1f}%  lookback={lookback}d  ❌ {e}")
            continue

        elapsed = time.perf_counter() - t0
        sc = score(result)

        row = {
            "cooling_h": cooling,
            "consolidation_pct": consolidation,
            "lookback_days": lookback,
            "total_signals": result.total_signals,
            "active_trades": result.active_trades,
            "winning_trades": result.winning_trades,
            "losing_trades": result.losing_trades,
            "win_rate_pct": round(result.win_rate * 100, 1),
            "return_pct": round(result.total_return_pct, 2),
            "final_capital": round(result.final_capital, 2),
            "avg_hold_h": round(result.avg_holding_hours, 1),
            "max_drawdown_pct": round(result.max_drawdown_pct, 2),
            # -- risk-adjusted --
            "profit_factor": result.profit_factor,
            "expectancy_pct": result.expectancy_pct,
            "avg_win_pct": result.avg_win_pct,
            "avg_loss_pct": result.avg_loss_pct,
            "rr_ratio": result.rr_ratio,
            "sharpe": result.sharpe_ratio,
            # -- time efficiency --
            "trades_per_month": result.trades_per_month,
            "avg_win_hold_h": result.avg_win_hold_h,
            "avg_loss_hold_h": result.avg_loss_hold_h,
            "cap_util_pct": result.capital_utilization_pct,
            "signal_conv_pct": result.signal_conversion_pct,
            # -- drawdown quality --
            "max_consec_losses": result.max_consecutive_losses,
            "max_consec_loss_pct": result.max_consec_loss_pct,
            # -- direction breakdown --
            "long_trades": result.long_trades,
            "short_trades": result.short_trades,
            "long_wr_pct": result.long_win_rate,
            "short_wr_pct": result.short_win_rate,
            "score": round(sc, 2),
        }
        results.append(row)

        marker = "✅" if result.active_trades >= 3 else "⚠️ "
        print(
            f"  [{i:3d}/{total}] cooling={cooling:2d}h  consol={consolidation:.1f}%  lookback={lookback:2d}d  "
            f"signals={result.total_signals:2d}  active={result.active_trades:2d}  "
            f"W/L={result.winning_trades}/{result.losing_trades}  "
            f"ret={result.total_return_pct:+7.2f}%  score={sc:+7.2f}  {marker}  ({elapsed:.1f}s)"
        )

    db.close()

    # Sort by score descending
    results.sort(key=lambda r: r["score"], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Display + save
# ---------------------------------------------------------------------------

def _print_top(results: list[dict], n: int = 10) -> None:
    top = [r for r in results if r["active_trades"] >= 3][:n]
    print(f"\n{'='*88}")
    print(f"  🏆 Top {len(top)} 组合（active_trades ≥ 3）")
    print(f"{'='*88}")
    header = (
        f"{'Rank':>4}  {'Cool':>4}  {'Cons':>5}  {'Look':>4}  "
        f"{'Act':>3}  {'W':>2}  {'L':>2}  {'WR%':>5}  "
        f"{'Ret%':>7}  {'PF':>5}  {'R:R':>5}  {'EV%':>6}  "
        f"{'Sharpe':>6}  {'MaxCL':>5}  {'Score':>7}"
    )
    print(header)
    print("-" * len(header))
    for rank, r in enumerate(top, 1):
        pf_str = f"{r['profit_factor']:>5.2f}" if r['profit_factor'] < 99 else "  ∞  "
        rr_str = f"{r['rr_ratio']:>5.2f}"         if r['rr_ratio'] < 99        else "  ∞  "
        lookback = r.get('lookback_days', '-')
        print(
            f"  {rank:>2}.  {r['cooling_h']:>4}h  {r['consolidation_pct']:>4.1f}%  {lookback:>3}d  "
            f"{r['active_trades']:>3}  "
            f"{r['winning_trades']:>2}  {r['losing_trades']:>2}  "
            f"{r['win_rate_pct']:>5.1f}  "
            f"{r['return_pct']:>+7.2f}%  "
            f"{pf_str}  {rr_str}  {r['expectancy_pct']:>+6.2f}  "
            f"{r['sharpe']:>6.3f}  {r['max_consec_losses']:>5}  "
            f"{r['score']:>+7.2f}"
        )


def _save_csv(results: list[dict], path: Path, symbol: str, start: datetime, end: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    print(f"\n📁 完整结果已保存: {path}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _default_consolidation_grid(amplitude_levels: str) -> list[float]:
    """Return the default consolidation grid based on the coin's amplitude_levels.

    Higher-volatility templates (sol, btc-swing) need wider consolidation bands.
    """
    return {
        "sol":  [1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0],   # SOL: high intraweek volatility
        "btc":  [0.5, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0],   # BTC: tighter moves weekly
        "eth":  [0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.5],   # ETH + most altcoins (default)
    }.get(amplitude_levels, [0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.5])

def main() -> None:
    all_symbols = _ALL_SYMBOLS
    default_cooling_values = [5, 10, 15, 20, 24, 36, 48]

    parser = argparse.ArgumentParser(
        description="Amplitude 参数网格搜索",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
所有可用币种（来自 coin_config.py）: {', '.join(all_symbols)}

示例:
  # ETH 默认 weekly 模式
  python -m backend.backtest.engine_v2.param_optimizer --symbol ETHUSDT

  # BTC 用 ETH weekly 引擎优化（关键参数！）
  python -m backend.backtest.engine_v2.param_optimizer --symbol BTCUSDT \\
      --model weekly --strategy eth

  # 自定义参数范围
  python -m backend.backtest.engine_v2.param_optimizer --symbol BNBUSDT \\
      --cooling 5 10 15 20 --consolidation 1.0 1.5 2.0
        """,
    )
    parser.add_argument("--symbol", default="ETHUSDT", choices=all_symbols,
                        help=f"交易对，可选: {', '.join(all_symbols)}")
    parser.add_argument("--model", default=None, choices=["weekly", "daily"],
                        help="强制指定回测模型（覆盖 coin_config 默认）。BTC 用 ETH 引擎时填 weekly")
    parser.add_argument("--strategy", default=None, choices=["eth", "sol", "btc"],
                        help="强制指定策略类（覆盖 coin_config 默认）。BTC 用 ETH 策略时填 eth")
    parser.add_argument("--start", default="2025-01-01", help="Train 开始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="结束日期 YYYY-MM-DD (默认: 今天)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="初始资金")
    parser.add_argument("--cooling", type=int, nargs="+", default=None,
                        help="冷却期候选值 (h)，例: --cooling 5 10 20")
    parser.add_argument("--consolidation", type=float, nargs="+", default=None,
                        help="盘整阈值候选值 (%%)，例: --consolidation 1.0 1.5 2.0")
    parser.add_argument("--lookback", type=int, nargs="+", default=None,
                        help="周期回望天数候选值，例: --lookback 5 7 10 14 (仅 weekly 模型生效)")
    parser.add_argument("--output", "-o", default=None,
                        help="结果 CSV 路径，例: reports/btc_weekly_opt.csv")
    parser.add_argument("--top", type=int, default=10, help="显示前 N 个结果 (默认 10)")
    args = parser.parse_args()

    symbol = args.symbol.upper()
    cfg = get_config(symbol)

    # Apply CLI overrides to coin_config
    if args.model or args.strategy:
        from dataclasses import replace as dc_replace
        overrides = {}
        if args.model:    overrides["model"]    = args.model
        if args.strategy: overrides["strategy"] = args.strategy
        # When switching BTC to weekly with ETH strategy, also switch amplitude_levels
        if args.strategy == "eth" and cfg.amplitude_levels == "btc":
            overrides["amplitude_levels"] = "eth"
        cfg = dc_replace(cfg, **overrides)
        print(f"  ⚠️  Config override: model={cfg.model}  strategy={cfg.strategy}  amp_levels={cfg.amplitude_levels}")

    levels = cfg.amplitude_levels or cfg.strategy
    cooling_values = args.cooling or default_cooling_values
    consolidation_values = args.consolidation or _default_consolidation_grid(levels)

    if not args.consolidation:
        print(f"  ┌─ amplitude_levels={levels!r} → consolidation grid: {consolidation_values}")

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = (
        datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        if args.end
        else datetime.now(tz=timezone.utc)
    )

    t_total = time.perf_counter()
    results = run_grid_search(
        symbol=symbol,
        cooling_values=cooling_values,
        consolidation_values=consolidation_values,
        start=start,
        end=end,
        initial_capital=args.capital,
        cfg_override=cfg,
        lookback_values=args.lookback,   # None → auto-default inside run_grid_search
    )
    elapsed_total = time.perf_counter() - t_total

    if not results:
        print("❌ 没有有效结果")
        sys.exit(1)

    _print_top(results, n=args.top)
    print(f"\n⏱️  总耗时: {elapsed_total:.1f}s  |  {len(results)} 组合完成")

    if args.output:
        _save_csv(results, Path(args.output), symbol, start, end)
    else:
        # Auto-save with timestamp
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        model_tag = f"_{cfg.model}" if args.model else ""
        auto_path = Path("reports") / f"{symbol.lower()}{model_tag}_opt_{ts}.csv"
        _save_csv(results, auto_path, symbol, start, end)


if __name__ == "__main__":
    main()
