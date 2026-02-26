"""Coin configuration registry for engine_v2 amplitude strategies.

This is the single source of truth for per-symbol parameters.
Add new symbols here; weekly_backtest.py, param_optimizer.py and the
duo backtest CLI commands all read from this file.

Walk-forward validation methodology:
  Train period: 2025-01-01 ~ 2025-09-30
  Test period:  2025-10-01 ~ present
  Score = return% + (WR - 50%) * 20 + min((PF-1)*5, 10) - max(0, (MaxDD-60%)^1.5 * 0.3)
        (active_trades >= 3 required; see param_optimizer.score())
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CoinConfig:
    """Per-symbol configuration for the amplitude weekly model."""

    # Strategy class name: "eth" (ETHAmplitudeStrategy) or "btc" (BTCAmplitudeStrategy)
    model: str                          # "weekly" | "daily"
    strategy: str                       # "eth" | "sol" | "btc"

    # Core parameters
    cooling_period_hours: int           # Hours to wait after each trade
    consolidation_threshold: float      # Consolidation amplitude % threshold
    consolidation_hours: int = 4        # Hours to confirm consolidation
    cycle_days: int = 15                # Max monitoring days before timeout
    weekly_lookback_days: int = 7       # Days used to compute weekly amplitude level

    # Amplitude levels (None = use strategy class defaults)
    amplitude_levels: Optional[str] = None  # "eth" | "sol" | "btc" | None

    # Metadata
    note: str = ""                      # Optimisation notes
    last_optimized: str = ""             # ISO date of last walk-forward run, e.g. "2026-02-19"

    # Fee modeling (per-side rate; round-trip = 2x)
    commission_rate: float = 0.0005      # 0.05% per side (Binance/OKX contract avg)
    slippage_pct:    float = 0.0005      # 0.05% market impact per side


# ---------------------------------------------------------------------------
# Registry — add new symbols here
# ---------------------------------------------------------------------------

COIN_CONFIGS: dict[str, CoinConfig] = {

    # ── BTC ──────────────────────────────────────────────────────────────
    # Walk-forward validated with ETH weekly engine (2025-01-01 ~ 2026-02-19)
    # Train (Jan~Sep 2025): cooling=36h consol=0.8% → score+289% (rank #4)
    # Test  (Oct 2025~now): cooling=36h consol=0.8% → score+576% (rank #3), WR=88.2%, MaxCL=1
    # Best balanced combo across both periods; legacy BTC swing model retired.
    # "BTCUSDT": CoinConfig(
    #     model="weekly",
    #     strategy="eth",
    #     cooling_period_hours=24,
    #     consolidation_threshold=0.8,
    #     weekly_lookback_days=7,
    #     amplitude_levels="eth",
    #     note="Full-cycle WF top1 (train 2022~2024, test 2025~): cooling=48h consol=1.2% (test+77.9% WR=67%, combo rank=2.0)",
    #     last_optimized="2026-02-19",
    # ),

    # ── ETH ──────────────────────────────────────────────────────────────
    # Grid search 2026-02-19 (cooling × consol × lookback):
    #   Rank #1: cooling=20h consol=1.5% lookback=5d → return+8806% WR=80.4% MaxCL=2
    #   Rank #2: cooling=20h consol=1.5% lookback=7d → return+3441% WR=85.7% MaxCL=1  ← 更稳健
    # → 待 WF 验证后更新为最终值；当前先用 rank#2 (更高胜率，最大连亏仅1次)
    # "ETHUSDT": CoinConfig(
    #     model="weekly",
    #     strategy="eth",
    #     cooling_period_hours=20,
    #     consolidation_threshold=1.5,
    #     weekly_lookback_days=5,
    #     amplitude_levels="eth",
    #     note="Grid 2026-02-19: cooling=20h consol=1.5% lookback=5d (WR=80.4% MaxCL=2 ret+8806%). Pending WF validation.",
    #     last_optimized="2026-02-19",
    # )

    
}


# ---------------------------------------------------------------------------
# coins.json — single config file (env params + levels per symbol)
# ---------------------------------------------------------------------------

def _load_extra_coins() -> dict[str, CoinConfig]:
    """Load user-defined coins from coins.json (same directory)."""
    import json
    from pathlib import Path

    _extra_file = Path(__file__).parent / "coins.json"
    if not _extra_file.exists():
        return {}

    with open(_extra_file, encoding="utf-8") as f:
        raw: dict = json.load(f)

    extra: dict[str, CoinConfig] = {}
    _valid_fields = {f.name for f in CoinConfig.__dataclass_fields__.values()}
    for symbol, params in raw.items():
        if symbol.startswith("_"):      # skip comment keys
            continue
        if not isinstance(params, dict):  # skip string-value comment keys e.g. "bnb_comment": "..."
            continue
        symbol = symbol.upper()
        # coins.json overrides built-in COIN_CONFIGS
        # Filter to known CoinConfig fields only (ignore unknown keys like 'levels', 'active')
        filtered = {k: v for k, v in params.items() if k in _valid_fields}
        try:
            extra[symbol] = CoinConfig(**filtered)
        except TypeError as e:
            import warnings
            warnings.warn(f"coins.json: skipping {symbol!r}: {e}")
    return extra


COIN_CONFIGS.update(_load_extra_coins())


def get_config(symbol: str) -> CoinConfig:
    """Return config for symbol, or raise KeyError with helpful message."""
    sym = symbol.upper()
    if sym not in COIN_CONFIGS:
        supported = ", ".join(sorted(COIN_CONFIGS.keys()))
        raise KeyError(
            f"No config for {sym!r}. Supported: {supported}\n"
            "To add a new symbol without touching Python, edit:\n"
            "  backend/backtest/engine_v2/coins.json"
        )
    return COIN_CONFIGS[sym]


def list_symbols() -> list[str]:
    return sorted(COIN_CONFIGS.keys())


def resolve_strategy(cfg: CoinConfig, symbol: str | None = None):
    """Instantiate the strategy object from a CoinConfig.

    If *symbol* is provided, per-coin inline levels from coins.json are used.
    Otherwise, falls back to template-based levels (cfg.amplitude_levels).
    """
    from .strategies import AmplitudeStrategy, load_levels

    # Level priority:
    #   1. cfg.amplitude_levels (explicit template override, e.g. "dsx")
    #   2. per-symbol inline levels from coins.json
    #   3. strategy-default template (cfg.strategy, e.g. "eth")
    levels = None
    if cfg.amplitude_levels:
        levels = load_levels(cfg.amplitude_levels)
    elif symbol:
        try:
            levels = load_levels(symbol)
        except KeyError:
            pass
    if levels is None:
        levels = load_levels(cfg.strategy)

    kwargs = dict(
        model=cfg.model,
        levels=levels,
        cooling_period_hours=cfg.cooling_period_hours,
        consolidation_threshold=cfg.consolidation_threshold,
        consolidation_hours=cfg.consolidation_hours,
        cycle_days=cfg.cycle_days,
    )
    # weekly_lookback_days only relevant for weekly model
    if cfg.model == "weekly":
        kwargs["weekly_lookback_days"] = cfg.weekly_lookback_days
    elif cfg.model in ("hourly", "dsx"):
        kwargs["hourly_lookback"] = 72  # DSX default: 72h rolling window

    return AmplitudeStrategy(**kwargs)


# ---------------------------------------------------------------------------
# CLI — manage coins.json without touching Python
# ---------------------------------------------------------------------------

def _extra_file_path():
    from pathlib import Path
    return Path(__file__).parent / "coins.json"


def _read_extra_raw() -> dict:
    import json
    p = _extra_file_path()
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _write_extra_raw(raw: dict) -> None:
    import json
    p = _extra_file_path()
    with open(p, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    print(f"✅ 已写入 {p}")


def main() -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="管理 coins.json（无需修改 Python 代码）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 添加新币种（使用默认参数，后续再跑 WF 优化）
  python -m backend.backtest.engine_v2.coin_config add NEWUSDT

  # 添加时指定参数
  python -m backend.backtest.engine_v2.coin_config add NEWUSDT \\
      --cooling 20 --consolidation 1.5 --lookback 7

  # 查看当前所有注册币种
  python -m backend.backtest.engine_v2.coin_config list

  # 从 coins.json 中移除
  python -m backend.backtest.engine_v2.coin_config remove NEWUSDT
        """,
    )
    sub = parser.add_subparsers(dest="cmd")

    # ── add ──
    p_add = sub.add_parser("add", help="添加新币种到 coins.json")
    p_add.add_argument("symbol", help="交易对，例: NEWUSDT")
    p_add.add_argument("--model", default="weekly", choices=["weekly", "daily", "hourly"])
    p_add.add_argument("--strategy", default="eth", choices=["eth", "sol", "btc"])
    p_add.add_argument("--cooling", type=int, default=20,
                       help="冷却期 (小时, 默认 %(default)s)")
    p_add.add_argument("--consolidation", type=float, default=1.5,
                       help="盘整阈值 %% (默认 %(default)s)")
    p_add.add_argument("--lookback", type=int, default=7,
                       help="振幅级别回望天数 (默认 %(default)s)")
    p_add.add_argument("--amplitude-levels", default="eth",
                       choices=["eth", "sol", "btc"],
                       help="振幅水位模板 (默认 eth)")
    p_add.add_argument("--note", default="", help="备注")
    p_add.add_argument("--force", action="store_true",
                       help="覆盖 coins.json 中已存在的条目")

    # ── list ──
    p_list = sub.add_parser("list", help="列出所有注册币种")
    p_list.add_argument("--active", action="store_true", help="只显示 active:true 的币")
    p_list.add_argument("--inactive", action="store_true", help="只显示 active:false 的币")

    # ── remove ──
    p_rm = sub.add_parser("remove", help="从 coins.json 中移除币种")
    p_rm.add_argument("symbol", help="交易对，例: NEWUSDT")

    # ── update ──
    p_upd = sub.add_parser("update", help="修改一个或多个币种的指定参数（其余字段不变）")
    p_upd.add_argument("symbols", nargs="+", help="交易对，支持多个，例: SOLUSDT XRPUSDT")
    p_upd.add_argument("--cooling", type=int, default=None, help="冷却期 (小时)")
    p_upd.add_argument("--consolidation", type=float, default=None, help="盘整阈值 %%")
    p_upd.add_argument("--lookback", type=int, default=None, help="振幅级别回望天数")
    p_upd.add_argument("--active", action="store_true", default=False,
                       help="将该币标记为 active:true")
    p_upd.add_argument("--deactivate", action="store_true", default=False,
                       help="将该币标记为 active:false")
    p_upd.add_argument("--note", default=None, help="备注")


    args = parser.parse_args()

    if args.cmd == "add":
        symbol = args.symbol.upper()
        if symbol in COIN_CONFIGS and symbol not in _read_extra_raw():
            print(f"⚠️  {symbol} 已在内置 coin_config.py 中，无法通过此命令覆盖。")
            sys.exit(1)
        raw = _read_extra_raw()
        if symbol in raw and not args.force:
            print(f"⚠️  {symbol} 已存在于 coins.json，使用 --force 覆盖。")
            sys.exit(1)
        # Resolve levels template and embed inline
        template_name = args.amplitude_levels
        all_data = _read_extra_raw()
        templates = all_data.get("_templates", {})
        template_levels = templates.get(template_name, templates.get("eth", []))

        raw[symbol] = {
            "model": args.model,
            "strategy": args.strategy,
            "cooling_period_hours": args.cooling,
            "consolidation_threshold": args.consolidation,
            "weekly_lookback_days": args.lookback,
            "levels": template_levels,
            "note": args.note or f"Added via CLI. Pending WF optimization.",
            "last_optimized": "",
            "active": False,
        }
        _write_extra_raw(raw)
        print(f"   {symbol}: cooling={args.cooling}h  consol={args.consolidation}%  lookback={args.lookback}d")
        print(f"\n💡 现在可以跑 Walk-Forward 优化:")
        print(f"   python -m backend.backtest.engine_v2.walk_forward --symbol {symbol} \\")
        print(f"       --train-start 2025-01-01 --train-end 2025-09-30 --test-start 2025-10-01")

    elif args.cmd == "update":
        if args.active and args.deactivate:
            print("⚠️  --active 和 --deactivate 不能同时使用")
            sys.exit(1)

        # Build change list once (same for all symbols)
        def _compute_changes(entry: dict) -> list[str]:
            changed: list[str] = []
            if args.cooling is not None:
                entry["cooling_period_hours"] = args.cooling
                changed.append(f"cooling={args.cooling}h")
            if args.consolidation is not None:
                entry["consolidation_threshold"] = args.consolidation
                changed.append(f"consol={args.consolidation}%")
            if args.lookback is not None:
                entry["weekly_lookback_days"] = args.lookback
                changed.append(f"lookback={args.lookback}d")
            if args.active:
                entry["active"] = True
                changed.append("active=true")
            if args.deactivate:
                entry["active"] = False
                changed.append("active=false")
            if args.note is not None:
                entry["note"] = args.note
                changed.append("note")
            return changed

        raw = _read_extra_raw()
        any_changed = False
        for sym_raw in args.symbols:
            symbol = sym_raw.upper()
            if symbol not in raw:
                if symbol in COIN_CONFIGS:
                    builtin = COIN_CONFIGS[symbol]
                    raw[symbol] = {
                        "model": builtin.model,
                        "strategy": builtin.strategy,
                        "cooling_period_hours": builtin.cooling_period_hours,
                        "consolidation_threshold": builtin.consolidation_threshold,
                        "weekly_lookback_days": builtin.weekly_lookback_days,
                        "amplitude_levels": builtin.amplitude_levels or builtin.strategy,
                        "note": builtin.note,
                        "last_optimized": builtin.last_optimized,
                    }
                    print(f"ℹ️  {symbol} 是内置币种，已复制到 coins.json 后修改")
                else:
                    print(f"❌ {symbol} 不在任何配置中（用 add 命令先添加），跳过")
                    continue
            entry = raw[symbol]
            changed = _compute_changes(entry)
            if not changed:
                print("⚠️  未指定任何要修改的字段（--cooling / --consolidation / --lookback / --active / --deactivate / --note）")
                sys.exit(1)
            raw[symbol] = entry
            print(f"✏️  {symbol}: {', '.join(changed)}")
            any_changed = True
        if any_changed:
            _write_extra_raw(raw)

    elif args.cmd == "list":
        raw_extra = _read_extra_raw()
        filter_active   = getattr(args, "active", False)
        filter_inactive = getattr(args, "inactive", False)

        rows = []
        for sym in sorted(COIN_CONFIGS.keys()):
            cfg = COIN_CONFIGS[sym]
            raw_entry = raw_extra.get(sym, {})
            activate = raw_entry.get("active", None)
            # Apply filter
            if filter_active   and activate is not True:  continue
            if filter_inactive and activate is not False: continue
            rows.append((sym, cfg, activate))

        title = ""
        if filter_active:   title = "  (仅 active:true)"
        if filter_inactive: title = "  (仅 active:false)"
        print(f"\n{'='*92}")
        print(f"  {'Symbol':<16} {'Strat':<5} {'Cool':>5} {'Cons':>6} {'Look':>5} {'Act':>4} {'LastOpt':<12} Note{title}")
        print(f"  {'-'*16} {'-'*5} {'-'*5} {'-'*6} {'-'*5} {'-'*4} {'-'*11} {' '}{'-'*20}")
        for sym, cfg, activate in rows:
            act_str = "✅" if activate is True else ("❌" if activate is False else " —")
            note_short = cfg.note[:40] + "…" if len(cfg.note) > 40 else cfg.note
            print(
                f"  {sym:<16} {cfg.strategy:<6} {cfg.cooling_period_hours:>2}h"
                f" {cfg.consolidation_threshold:>6.1f}% {cfg.weekly_lookback_days:>3}d"
                f" {act_str:>3}  {cfg.last_optimized or '—':<12} {note_short}"
            )
        active_count = sum(
            1 for v in raw_extra.values()
            if isinstance(v, dict) and v.get("active") is True
        )
        print(f"{'='*92}")
        print(f"  显示: {len(rows)} 个  |  全部: {len(COIN_CONFIGS)} 个  |  active:true = {active_count} 个")

    elif args.cmd == "remove":
        symbol = args.symbol.upper()
        raw = _read_extra_raw()
        if symbol not in raw:
            print(f"❌ {symbol} 不在 coins.json 中（内置币种无法通过此命令移除）")
            sys.exit(1)
        del raw[symbol]
        _write_extra_raw(raw)
        print(f"🗑  {symbol} 已从 coins.json 移除")

    else:
        parser.print_help()


# ---------------------------------------------------------------------------
# Public helper — called by walk_forward / bulk_walk_forward after WF run
# ---------------------------------------------------------------------------

def update_extra_json(
    symbol: str,
    cooling_period_hours: int,
    consolidation_threshold: float,
    weekly_lookback_days: int,
    note: str = "",
    last_optimized: str = "",
) -> None:
    """Write (or update) a symbol's optimized params into coins.json.

    - If the symbol already exists in coins.json, only the param fields
      are overwritten; comment keys and other user-added fields are preserved.
    - If the symbol is in the built-in COIN_CONFIGS but NOT in coins.json,
      this function still writes a new entry (allowing user-side overrides).
    """
    from datetime import date as _date

    symbol = symbol.upper()
    raw = _read_extra_raw()

    existing = raw.get(symbol, {})
    existing.update({
        "cooling_period_hours": cooling_period_hours,
        "consolidation_threshold": consolidation_threshold,
        "weekly_lookback_days": weekly_lookback_days,
    })
    if note:
        existing["note"] = note
    existing["last_optimized"] = last_optimized or str(_date.today())

    # Ensure required fields are present (for brand-new entries)
    existing.setdefault("model", "weekly")
    existing.setdefault("strategy", "eth")
    existing.setdefault("amplitude_levels", "eth")

    raw[symbol] = existing
    _write_extra_raw(raw)
    print(
        f"  💾 {symbol} → coins.json  "
        f"cooling={cooling_period_hours}h  "
        f"consol={consolidation_threshold}%  "
        f"lookback={weekly_lookback_days}d"
    )


if __name__ == "__main__":
    main()
