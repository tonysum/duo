"""Bayesian Level Optimizer — Optuna TPE for amplitude level parameters.

Optimizes per-level parameters (take_profit_pct, stop_loss_pct, confirm,
leverage, invest_ratio) using Bayesian optimization (TPE sampler), which
is far more efficient than grid search for high-dimensional spaces.

Usage:
    # Quick: only TP/SL (8-dim, 100 trials, ~3 min)
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --params tp,sl --trials 100

    # Standard: TP/SL/confirm (12-dim, 300 trials, ~10 min)
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --trials 300

    # Full: all 5 params (20-dim, 500 trials, ~20 min)
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --params all --trials 500

    # Walk-Forward mode (train + test)
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --trials 300 \\
        --train-start 2025-01-01 --train-end 2025-09-30 \\
        --test-start 2025-10-01

    # Only optimize specific levels
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --levels micro,small

    # Write best params to JSON
    python -m backend.backtest.engine_v2.level_optimizer \\
        --symbol ETHUSDT --trials 300 --update
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from copy import deepcopy
from dataclasses import replace as dc_replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import optuna

from .models import AmplitudeLevel
from ._amplitude_strategy import AmplitudeStrategy, load_levels
from .account import Account
from .coin_config import COIN_CONFIGS, CoinConfig, get_config
from .data_feed import DataFeed
from .execution import Execution
from .param_optimizer import score
from .runner import Runner, RunResult


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


# Parameter keys → user-facing names
_PARAM_LABELS = {
    # per-level params
    "tp": "take_profit_pct",
    "sl": "stop_loss_pct",
    "confirm": "confirm",
    "leverage": "leverage",
    "invest": "invest_ratio",
    # env params (from param_optimizer)
    "cooling": "cooling_period_hours",
    "consolidation": "consolidation_threshold",
    "lookback": "weekly_lookback_days",
}

# Environment param keys (not per-level)
_ENV_PARAMS = {"cooling", "consolidation", "lookback"}

# Default: optimise tp, sl, confirm
_DEFAULT_PARAMS = ["tp", "sl", "confirm"]


# ---------------------------------------------------------------------------
# Single backtest run with custom levels
# ---------------------------------------------------------------------------

def _run_with_levels(
    symbol: str,
    cfg: CoinConfig,
    levels: list[AmplitudeLevel],
    start: datetime,
    end: datetime,
    feed: DataFeed,
    initial_capital: float = 10_000.0,
    *,
    cooling: int | None = None,
    consolidation: float | None = None,
    lookback: int | None = None,
) -> RunResult:
    """Run a backtest using *custom* amplitude levels and optional env overrides."""
    cool = cooling if cooling is not None else cfg.cooling_period_hours
    consol = consolidation if consolidation is not None else cfg.consolidation_threshold
    lb = lookback if lookback is not None else cfg.weekly_lookback_days

    strategy = AmplitudeStrategy(
        model=cfg.model,
        levels=levels,
        cooling_period_hours=cool,
        consolidation_threshold=consol,
        consolidation_hours=cfg.consolidation_hours,
        cycle_days=cfg.cycle_days,
        weekly_lookback_days=lb,
    )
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
        cooling_period_hours=cool,
        consolidation_threshold=consol,
        weekly_lookback_days=lb,
    )
    return runner.run(symbol, start, end, model=cfg.model)


# ---------------------------------------------------------------------------
# Objective function
# ---------------------------------------------------------------------------

def _build_objective(
    symbol: str,
    cfg: CoinConfig,
    base_levels: list[AmplitudeLevel],
    start: datetime,
    end: datetime,
    feed: DataFeed,
    opt_params: list[str],
    opt_level_keys: list[str] | None,
    initial_capital: float = 10_000.0,
):
    """Return a closure suitable as ``study.optimize(objective, ...)``."""

    target_keys = opt_level_keys or [lv.key for lv in base_levels]

    def objective(trial: optuna.Trial) -> float:
        # --- env params (shared across all levels) ---
        cooling_val = None
        consolidation_val = None
        lookback_val = None

        if "cooling" in opt_params:
            cooling_val = trial.suggest_int("cooling", 4, 48, step=2)
        if "consolidation" in opt_params:
            consolidation_val = trial.suggest_float("consolidation", 0.5, 5.0, step=0.1)
        if "lookback" in opt_params and cfg.model == "weekly":
            lookback_val = trial.suggest_int("lookback", 3, 21)

        # --- per-level params ---
        new_levels: list[AmplitudeLevel] = []

        for lv in base_levels:
            if lv.key not in target_keys:
                new_levels.append(lv)
                continue

            tp = lv.take_profit_pct
            sl = lv.stop_loss_pct
            confirm = lv.confirm
            leverage = int(lv.leverage)
            invest = lv.invest_ratio

            if "tp" in opt_params:
                lo = round(max(0.5, lv.take_profit_pct * 0.4), 1)
                hi = round(lv.take_profit_pct * 2.5, 1)
                tp = trial.suggest_float(f"{lv.key}_tp", lo, hi, step=0.1)

            if "sl" in opt_params:
                lo = round(max(0.5, lv.stop_loss_pct * 0.4), 1)
                max_sl = 100.0 / max(leverage, 1)
                hi = round(min(lv.stop_loss_pct * 2.5, max_sl), 1)
                if hi <= lo:
                    hi = lo + 0.1
                sl = trial.suggest_float(f"{lv.key}_sl", lo, hi, step=0.1)

            if "confirm" in opt_params:
                lo = round(max(0.3, lv.confirm * 0.4), 1)
                hi = round(lv.confirm * 2.5, 1)
                if hi <= lo:
                    hi = lo + 0.1
                confirm = trial.suggest_float(f"{lv.key}_confirm", lo, hi, step=0.1)

            if "leverage" in opt_params:
                lo = max(1, leverage // 2)
                hi = min(20, leverage * 2)
                leverage = trial.suggest_int(f"{lv.key}_leverage", lo, hi)

            if "invest" in opt_params:
                invest = trial.suggest_float(
                    f"{lv.key}_invest", 0.05, 0.20, step=0.05
                )

            new_levels.append(AmplitudeLevel(
                key=lv.key,
                name=lv.name,
                amplitude=lv.amplitude,
                confirm=confirm,
                take_profit_pct=tp,
                leverage=float(leverage),
                stop_loss_pct=sl,
                invest_ratio=invest,
                daily_amp_threshold=lv.daily_amp_threshold,
                hourly_amp_threshold=lv.hourly_amp_threshold,
                hourly_count_threshold=lv.hourly_count_threshold,
            ))

        try:
            result = _run_with_levels(
                symbol, cfg, new_levels, start, end, feed, initial_capital,
                cooling=cooling_val,
                consolidation=consolidation_val,
                lookback=lookback_val,
            )
            return score(result)
        except Exception:
            return -999.0

    return objective


# ---------------------------------------------------------------------------
# Optimize
# ---------------------------------------------------------------------------

def optimize(
    symbol: str,
    n_trials: int = 300,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    opt_params: Optional[list[str]] = None,
    opt_level_keys: Optional[list[str]] = None,
    initial_capital: float = 10_000.0,
) -> tuple[optuna.Study, list[AmplitudeLevel]]:
    """Run Bayesian optimization.

    Returns:
        (study, best_levels)
    """
    cfg = get_config(symbol)
    base_levels = load_levels(symbol)
    params = opt_params or _DEFAULT_PARAMS

    if start is None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    if end is None:
        end = datetime.now(timezone.utc)

    from backend.data.postgres import get_postgres_db
    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)

    objective = _build_objective(
        symbol, cfg, base_levels, start, end, feed,
        params, opt_level_keys, initial_capital,
    )

    # Suppress Optuna's verbose logging
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    study = optuna.create_study(
        direction="maximize",
        sampler=optuna.samplers.TPESampler(seed=42),
        study_name=f"{symbol}_level_opt",
    )

    target_keys = opt_level_keys or [lv.key for lv in base_levels]
    level_params = [p for p in params if p not in _ENV_PARAMS]
    env_params = [p for p in params if p in _ENV_PARAMS]
    n_dims = len(level_params) * len(target_keys) + len(env_params)
    print(f"\n{'='*65}")
    print(f"  🧬 贝叶斯优化 — {symbol}")
    if level_params:
        print(f"  级别参数: {', '.join(level_params)} × {len(target_keys)} 级")
    if env_params:
        print(f"  环境参数: {', '.join(env_params)}")
    print(f"  维度: {n_dims}")
    print(f"  级别: {', '.join(target_keys)}")
    print(f"  期间: {start.date()} ~ {end.date()}")
    print(f"  试验: {n_trials}")
    print(f"{'='*65}\n")

    t0 = time.time()

    def _callback(study, trial):
        elapsed = time.time() - t0
        pct = (trial.number + 1) / n_trials * 100
        try:
            best = study.best_value
            best_str = f"{best:+.1f}"
        except ValueError:
            best_str = "N/A"
        sys.stdout.write(
            f"\r  [{pct:5.1f}%] trial {trial.number + 1}/{n_trials}"
            f"  best={best_str}  elapsed={elapsed:.0f}s"
        )
        sys.stdout.flush()

    study.optimize(objective, n_trials=n_trials, callbacks=[_callback])
    elapsed = time.time() - t0
    print(f"\n\n  完成! {n_trials} trials in {elapsed:.1f}s\n")

    best_levels = _reconstruct_levels(base_levels, study.best_params, params, target_keys)

    # Extract env params from best trial
    bp = study.best_params
    best_env = {}
    if "cooling" in bp:
        best_env["cooling"] = bp["cooling"]
    if "consolidation" in bp:
        best_env["consolidation"] = bp["consolidation"]
    if "lookback" in bp:
        best_env["lookback"] = bp["lookback"]

    db.close()
    return study, best_levels, best_env


def _reconstruct_levels(
    base_levels: list[AmplitudeLevel],
    best_params: dict,
    opt_params: list[str],
    target_keys: list[str],
) -> list[AmplitudeLevel]:
    """Rebuild AmplitudeLevel list from Optuna best_params."""
    new_levels = []
    for lv in base_levels:
        if lv.key not in target_keys:
            new_levels.append(lv)
            continue

        tp = best_params.get(f"{lv.key}_tp", lv.take_profit_pct)
        sl = best_params.get(f"{lv.key}_sl", lv.stop_loss_pct)
        confirm = best_params.get(f"{lv.key}_confirm", lv.confirm)
        leverage = float(best_params.get(f"{lv.key}_leverage", lv.leverage))
        invest = best_params.get(f"{lv.key}_invest", lv.invest_ratio)

        new_levels.append(AmplitudeLevel(
            key=lv.key, name=lv.name, amplitude=lv.amplitude,
            confirm=confirm, take_profit_pct=tp, leverage=leverage,
            stop_loss_pct=sl, invest_ratio=invest,
            daily_amp_threshold=lv.daily_amp_threshold,
            hourly_amp_threshold=lv.hourly_amp_threshold,
            hourly_count_threshold=lv.hourly_count_threshold,
        ))
    return new_levels


# ---------------------------------------------------------------------------
# Walk-Forward
# ---------------------------------------------------------------------------

def walk_forward(
    symbol: str,
    n_trials: int = 300,
    train_start: Optional[datetime] = None,
    train_end: Optional[datetime] = None,
    test_start: Optional[datetime] = None,
    test_end: Optional[datetime] = None,
    opt_params: Optional[list[str]] = None,
    opt_level_keys: Optional[list[str]] = None,
    initial_capital: float = 10_000.0,
) -> dict:
    """Train on one period, validate on another."""
    if train_start is None:
        train_start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    if train_end is None:
        train_end = datetime(2025, 9, 30, tzinfo=timezone.utc)
    if test_start is None:
        test_start = datetime(2025, 10, 1, tzinfo=timezone.utc)
    if test_end is None:
        test_end = datetime.now(timezone.utc)

    print("=" * 65)
    print("  📊 Walk-Forward Level Optimization")
    print(f"  训练期: {train_start.date()} ~ {train_end.date()}")
    print(f"  测试期: {test_start.date()} ~ {test_end.date()}")
    print("=" * 65)

    # --- Train ---
    print("\n  ▶ Phase 1: 训练期优化")
    study, best_levels, best_env = optimize(
        symbol, n_trials, train_start, train_end,
        opt_params, opt_level_keys, initial_capital,
    )
    train_score = study.best_value

    # --- Test ---
    print("  ▶ Phase 2: 测试期验证")
    cfg = get_config(symbol)
    from backend.data.postgres import get_postgres_db
    db = get_postgres_db()
    db.connect()
    feed = DataFeed(db)

    test_result = _run_with_levels(
        symbol, cfg, best_levels, test_start, test_end, feed, initial_capital,
        cooling=best_env.get("cooling"),
        consolidation=best_env.get("consolidation"),
        lookback=best_env.get("lookback"),
    )
    test_score_val = score(test_result)

    # Also run baseline (current JSON levels) on test period
    base_levels = load_levels(cfg.amplitude_levels or cfg.strategy)
    base_result = _run_with_levels(
        symbol, cfg, base_levels, test_start, test_end, feed, initial_capital
    )
    base_score_val = score(base_result)
    db.close()

    # --- Report ---
    print(f"\n{'='*65}")
    print(f"  📊 Walk-Forward 结果 — {symbol}")
    print(f"{'='*65}")
    print(f"  {'':20s} {'训练期':>10s}  {'测试期':>10s}")
    print(f"  {'优化后':20s} {train_score:>+10.1f}  {test_score_val:>+10.1f}")
    print(f"  {'当前基线':20s} {'—':>10s}  {base_score_val:>+10.1f}")
    improvement = test_score_val - base_score_val
    print(f"  {'提升':20s} {'':>10s}  {improvement:>+10.1f}")

    # Overfit warning
    if train_score > 0 and test_score_val < train_score * 0.4:
        print("\n  ⚠️  警告: 测试期 score < 训练期 40%, 可能过拟合!")
    elif improvement < 0:
        print("\n  ⚠️  警告: 优化后测试期表现不如基线")
    else:
        print(f"\n  ✅ 测试期有效提升 {improvement:+.1f} 分")
    print()

    if best_env:
        _print_env_params(best_env, cfg)
    _print_levels(best_levels, base_levels)

    return {
        "study": study,
        "best_levels": best_levels,
        "best_env": best_env,
        "train_score": train_score,
        "test_score": test_score_val,
        "base_score": base_score_val,
        "test_result": test_result,
    }


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def _print_env_params(env: dict, cfg: CoinConfig):
    """Pretty-print optimized environment parameters."""
    labels = {
        "cooling": ("冷却期(h)", cfg.cooling_period_hours),
        "consolidation": ("盘整阈值(%)", cfg.consolidation_threshold),
        "lookback": ("回望(d)", cfg.weekly_lookback_days),
    }
    print(f"  {'环境参数':<8s}  {'参数':<16s}  {'当前':>8s}  {'优化后':>8s}  {'变化':>8s}")
    print(f"  {'─'*8}  {'─'*16}  {'─'*8}  {'─'*8}  {'─'*8}")
    for key, val in env.items():
        label, base = labels.get(key, (key, 0))
        diff = val - base
        print(f"  {'':8s}  {label:<16s}  {base:>8.1f}  {val:>8.1f}  {diff:>+8.1f}")
    print()


def _print_levels(
    new_levels: list[AmplitudeLevel],
    base_levels: list[AmplitudeLevel],
):
    """Pretty-print comparison of base vs optimized levels."""
    base_map = {lv.key: lv for lv in base_levels}
    print(f"  {'级别':<8s}  {'参数':<16s}  {'当前':>8s}  {'优化后':>8s}  {'变化':>8s}")
    print(f"  {'─'*8}  {'─'*16}  {'─'*8}  {'─'*8}  {'─'*8}")

    for lv in new_levels:
        b = base_map.get(lv.key)
        if not b:
            continue
        fields = [
            ("take_profit_pct", lv.take_profit_pct, b.take_profit_pct),
            ("stop_loss_pct", lv.stop_loss_pct, b.stop_loss_pct),
            ("confirm", lv.confirm, b.confirm),
            ("leverage", lv.leverage, b.leverage),
            ("invest_ratio", lv.invest_ratio, b.invest_ratio),
        ]
        first = True
        for fname, new_val, old_val in fields:
            if new_val != old_val:
                diff = new_val - old_val
                label = lv.key if first else ""
                print(f"  {label:<8s}  {fname:<16s}  {old_val:>8.2f}  {new_val:>8.2f}  {diff:>+8.2f}")
                first = False
        if first:
            print(f"  {lv.key:<8s}  (unchanged)")


# ---------------------------------------------------------------------------
# JSON update
# ---------------------------------------------------------------------------

_COINS_JSON = Path(__file__).parent / "coins.json"

# Mapping from optimizer key → JSON key
_ENV_JSON_KEYS = {
    "cooling": "cooling_period_hours",
    "consolidation": "consolidation_threshold",
    "lookback": "weekly_lookback_days",
}


def _save_config(
    symbol: str,
    levels: list[AmplitudeLevel],
    env: dict | None = None,
    path: Path | None = None,
):
    """Write optimized levels + env params to coins.json[symbol]."""
    target = path or _COINS_JSON
    with open(target, encoding="utf-8") as f:
        data = json.load(f)

    if symbol not in data:
        print(f"  ⚠️  {symbol} 不在 {target.name} 中，跳过写入")
        return

    # Update levels inline
    level_map = {lv.key: lv for lv in levels}
    for entry in data[symbol].get("levels", []):
        key = entry["key"]
        if key in level_map:
            lv = level_map[key]
            entry["take_profit_pct"] = round(lv.take_profit_pct, 2)
            entry["stop_loss_pct"] = round(lv.stop_loss_pct, 2)
            entry["confirm"] = round(lv.confirm, 2)
            entry["leverage"] = round(lv.leverage, 1)
            entry["invest_ratio"] = round(lv.invest_ratio, 3)

    # Update env params
    if env:
        for opt_key, val in env.items():
            json_key = _ENV_JSON_KEYS.get(opt_key, opt_key)
            old = data[symbol].get(json_key)
            data[symbol][json_key] = val
            if old is not None and old != val:
                print(f"     {json_key}: {old} → {val}")

    # Update last_optimized
    data[symbol]["last_optimized"] = datetime.now().strftime("%Y-%m-%d")

    with open(target, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"  ✅ 已写入 {target}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="贝叶斯优化 amplitude level 参数 (Optuna TPE)"
    )
    parser.add_argument("--symbol", "-s", required=True, help="交易对 (e.g. ETHUSDT)")
    parser.add_argument("--trials", "-n", type=int, default=300, help="试验次数 (default: 300)")
    parser.add_argument(
        "--params", "-p", default="tp,sl,confirm",
        help="要优化的参数 (逗号分隔): tp,sl,confirm,leverage,invest,cooling,consolidation,lookback,all (default: tp,sl,confirm)"
    )
    parser.add_argument(
        "--levels", "-l", default=None,
        help="只优化特定级别 (逗号分隔): micro,small,medium,large (default: all)"
    )
    parser.add_argument("--capital", type=float, default=10_000, help="初始资金")

    # Simple mode (no walk-forward)
    parser.add_argument("--start", default=None, help="回测开始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="回测结束日期 YYYY-MM-DD")

    # Walk-forward mode
    parser.add_argument("--train-start", default=None, help="训练期开始")
    parser.add_argument("--train-end", default=None, help="训练期结束")
    parser.add_argument("--test-start", default=None, help="测试期开始")
    parser.add_argument("--test-end", default=None, help="测试期结束")

    parser.add_argument("--update", action="store_true", help="写入最优参数到 coins.json")

    args = parser.parse_args()

    # Parse params
    if args.params == "all":
        opt_params = list(_PARAM_LABELS.keys())
    else:
        opt_params = [p.strip() for p in args.params.split(",")]
        for p in opt_params:
            if p not in _PARAM_LABELS:
                print(f"❌ 未知参数: {p}  (可选: {', '.join(_PARAM_LABELS.keys())})")
                sys.exit(1)

    # Parse levels
    opt_level_keys = None
    if args.levels:
        opt_level_keys = [k.strip() for k in args.levels.split(",")]

    # Parse dates
    def _date(s):
        return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc) if s else None

    is_wf = args.train_start is not None

    if is_wf:
        wf_result = walk_forward(
            symbol=args.symbol,
            n_trials=args.trials,
            train_start=_date(args.train_start),
            train_end=_date(args.train_end),
            test_start=_date(args.test_start),
            test_end=_date(args.test_end),
            opt_params=opt_params,
            opt_level_keys=opt_level_keys,
            initial_capital=args.capital,
        )
        best_levels = wf_result["best_levels"]
        best_env = wf_result.get("best_env", {})
    else:
        study, best_levels, best_env = optimize(
            symbol=args.symbol,
            n_trials=args.trials,
            start=_date(args.start),
            end=_date(args.end),
            opt_params=opt_params,
            opt_level_keys=opt_level_keys,
            initial_capital=args.capital,
        )
        # Print comparison
        cfg = get_config(args.symbol)
        base_levels = load_levels(args.symbol)
        if best_env:
            _print_env_params(best_env, cfg)
        _print_levels(best_levels, base_levels)

    if args.update:
        _save_config(args.symbol, best_levels, best_env if best_env else None)
    else:
        print("  💡 加 --update 可写入 coins.json\n")


if __name__ == "__main__":
    main()
