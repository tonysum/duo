#!/usr/bin/env python3
"""SOL Amplitude Parameter Grid Search — uses the REAL AmplitudeEngine.

Strategy: preload all candle data ONCE into memory, then monkey-patch the
engine's 4 data-loading methods so every combo reuses cached data without
any DB round-trips. All business logic (state machine, capital management,
trade resolution) is 100% identical to the real engine.

Run with:
    .venv/bin/python backend/backtest/sol_optimize.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import csv
import time
from datetime import datetime, timedelta, timezone
from itertools import product
from typing import Optional

from backend.data.postgres import get_postgres_db
from backend.strategies.btc_amplitude import AmplitudeLevel, Candle
from backend.strategies.eth_amplitude import ETHAmplitudeStrategy
from backend.backtest.amplitude_engine import AmplitudeEngine, AmplitudeEngineConfig

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SYMBOL   = "SOLUSDT"
START    = datetime(2025, 1, 1, tzinfo=timezone.utc)
END      = datetime(2026, 2, 18, tzinfo=timezone.utc)
CAPITAL  = 10_000.0
LOOKBACK = 7

# ---------------------------------------------------------------------------
# Search space (SOL-tuned ranges)
# ---------------------------------------------------------------------------

CONSOLIDATION_THRESHOLDS = [1.5, 2.0, 2.5, 3.0, 3.5]
COOLING_PERIODS          = [6, 10, 14, 20]

# micro level (SOL micro amplitude=12.0, larger moves than ETH)
MICRO_CONFIRMS  = [2.0, 3.0, 4.0, 5.0]
MICRO_TARGETS   = [5.0, 6.0, 7.5, 9.0]
MICRO_LEVERAGES = [10, 12, 15, 18]
MICRO_SL        = [4.0, 5.0, 6.0, 7.0]

# small level (phase 2 only)
SMALL_CONFIRMS  = [4.0, 5.0, 6.0, 7.0]
SMALL_TARGETS   = [6.0, 7.0, 8.0, 10.0]
SMALL_LEVERAGES = [3, 4, 5]
SMALL_SL        = [8.0, 10.0, 12.0]

# Fixed params for medium/large/huge (not swept)
MEDIUM_PARAMS = dict(amplitude=25.0, confirm=12.0, target=5.0,  leverage=6, stop_loss_pct=10.0, hourly_amp_threshold=7.0)
LARGE_PARAMS  = dict(amplitude=35.0, confirm=21.0, target=13.0, leverage=2, stop_loss_pct=15.0, daily_amp_threshold=20.0)
HUGE_PARAMS   = dict(amplitude=36.0, confirm=25.0, target=18.0, leverage=3, stop_loss_pct=25.0)

# ---------------------------------------------------------------------------
# Data preloading
# ---------------------------------------------------------------------------

def preload_all(db, symbol: str, start: datetime, end: datetime):
    """Load all required candle data once into memory."""
    sym = symbol.upper()

    # 1h candles
    table_1h = f"K1h{sym}"
    start_ms = int(start.timestamp() * 1000)
    end_ms   = int(end.timestamp() * 1000)
    with db.conn.cursor() as cur:
        cur.execute(
            f'SELECT open_time, open, high, low, close, volume '
            f'FROM "{table_1h}" WHERE open_time >= %s AND open_time <= %s ORDER BY open_time',
            [start_ms, end_ms],
        )
        rows_1h = cur.fetchall()
    candles_1h = [
        Candle(
            open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
            open=float(r[1]), high=float(r[2]), low=float(r[3]),
            close=float(r[4]), volume=float(r[5]) if r[5] else 0.0,
        )
        for r in rows_1h
    ]

    # 5m candles indexed by hour_ms → list[Candle]
    table_5m = f"K5m{sym}"
    try:
        with db.conn.cursor() as cur:
            cur.execute(
                f'SELECT open_time, open, high, low, close '
                f'FROM "{table_5m}" WHERE open_time >= %s AND open_time <= %s ORDER BY open_time',
                [start_ms, end_ms],
            )
            rows_5m = cur.fetchall()
    except Exception:
        rows_5m = []
    candles_5m_idx: dict[int, list[Candle]] = {}
    for r in rows_5m:
        c = Candle(
            open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
            open=float(r[1]), high=float(r[2]), low=float(r[3]), close=float(r[4]),
        )
        hour_ms = (r[0] // 3_600_000) * 3_600_000
        candles_5m_idx.setdefault(hour_ms, []).append(c)

    # Daily candles indexed by open_time_ms → (high, low)
    table_1d = f"K1d{sym}"
    extra_start_ms = int((start - timedelta(days=LOOKBACK + 2)).timestamp() * 1000)
    try:
        with db.conn.cursor() as cur:
            cur.execute(
                f'SELECT open_time, high, low FROM "{table_1d}" '
                f'WHERE open_time >= %s AND open_time <= %s ORDER BY open_time',
                [extra_start_ms, end_ms],
            )
            rows_1d = cur.fetchall()
    except Exception:
        rows_1d = []
    daily_idx: dict[int, tuple[float, float]] = {r[0]: (float(r[1]), float(r[2])) for r in rows_1d}

    return candles_1h, candles_5m_idx, daily_idx


# ---------------------------------------------------------------------------
# Monkey-patch helpers
# ---------------------------------------------------------------------------

def patch_engine(engine: AmplitudeEngine,
                 candles_1h: list[Candle],
                 candles_5m_idx: dict[int, list[Candle]],
                 daily_idx: dict[int, tuple[float, float]],
                 lookback_days: int) -> None:
    """Replace the engine's DB-hitting data methods with in-memory versions."""

    def _load_1h_candles(symbol, start, end):
        s = int(start.timestamp() * 1000)
        e = int(end.timestamp() * 1000)
        return [c for c in candles_1h if s <= int(c.open_time.timestamp() * 1000) <= e]

    def _load_5m_candles(symbol, start, end):
        s_ms = int(start.timestamp() * 1000)
        e_ms = int(end.timestamp() * 1000)
        result = []
        cur_ms = (s_ms // 3_600_000) * 3_600_000
        while cur_ms <= e_ms:
            for c in candles_5m_idx.get(cur_ms, []):
                c_ms = int(c.open_time.timestamp() * 1000)
                if s_ms <= c_ms <= e_ms:
                    result.append(c)
            cur_ms += 3_600_000
        return result

    def _get_daily_amp(symbol, dt):
        day_start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        day_start_ms = int(day_start.timestamp() * 1000)
        day_end_ms = day_start_ms + 86_400_000
        for ms, (h, l) in daily_idx.items():
            if day_start_ms <= ms < day_end_ms and l > 0:
                return (h - l) / l * 100
        return None

    def _get_weekly_level(symbol, dt):
        end_ms = int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        start_ms = end_ms - lookback_days * 86_400_000
        highs, lows = [], []
        for ms, (h, l) in daily_idx.items():
            if start_ms <= ms < end_ms:
                highs.append(h); lows.append(l)
        if highs and lows:
            weekly_high = max(highs)
            weekly_low = min(lows)
            return engine.strategy.determine_weekly_level(weekly_high, weekly_low)
        return "micro"

    import types
    engine._load_1h_candles  = types.MethodType(lambda self, s, st, en: _load_1h_candles(s, st, en), engine)
    engine._load_5m_candles  = types.MethodType(lambda self, s, st, en: _load_5m_candles(s, st, en), engine)
    engine._get_daily_amp    = types.MethodType(lambda self, s, dt: _get_daily_amp(s, dt), engine)
    engine._get_weekly_level = types.MethodType(lambda self, s, dt: _get_weekly_level(s, dt), engine)


# ---------------------------------------------------------------------------
# Level builder
# ---------------------------------------------------------------------------

def make_levels(mc, mt, mlv, msl, sc, st, slv, ssl) -> list[AmplitudeLevel]:
    return [
        AmplitudeLevel(key="micro",  name="微幅", amplitude=12.0, confirm=mc, target=mt,
                       leverage=mlv, stop_loss_pct=msl, invest_ratio=0.2),
        AmplitudeLevel(key="small",  name="小幅", amplitude=18.0, confirm=sc, target=st,
                       leverage=slv, stop_loss_pct=ssl, invest_ratio=0.2,
                       hourly_count_threshold={"count": 3, "amp": 3.5}),
        AmplitudeLevel(key="medium", name="中幅", **MEDIUM_PARAMS, invest_ratio=0.2),
        AmplitudeLevel(key="large",  name="大幅", **LARGE_PARAMS,  invest_ratio=0.2),
        AmplitudeLevel(key="huge",   name="巨幅", **HUGE_PARAMS,   invest_ratio=0.2),
    ]


def make_engine(cons, cool, levels, candles_1h, candles_5m_idx, daily_idx) -> AmplitudeEngine:
    cfg = AmplitudeEngineConfig(
        initial_capital=CAPITAL,
        consolidation_threshold=cons,
        cooling_period_hours=cool,
        weekly_lookback_days=LOOKBACK,
        start_date=START,
        end_date=END,
    )
    strategy = ETHAmplitudeStrategy(
        amplitude_levels=levels,
        cooling_period_hours=cool,
        consolidation_hours=cfg.consolidation_hours,
        consolidation_threshold=cons,
        cycle_days=cfg.cycle_days,
        weekly_lookback_days=LOOKBACK,
    )
    engine = AmplitudeEngine(cfg, strategy, model="weekly", verbose=False)
    patch_engine(engine, candles_1h, candles_5m_idx, daily_idx, LOOKBACK)
    return engine


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    t0 = time.perf_counter()

    print(f"Loading candle data for {SYMBOL}...")
    db = get_postgres_db()
    db.connect()
    candles_1h, candles_5m_idx, daily_idx = preload_all(db, SYMBOL, START, END)
    print(f"  1h candles: {len(candles_1h)}")
    print(f"  5m hour buckets: {len(candles_5m_idx)}")
    print(f"  Daily candles: {len(daily_idx)}")
    print(f"  Load time: {time.perf_counter()-t0:.1f}s\n")

    # Phase 1: sweep consolidation + cooling + micro (fix small at defaults)
    small_defaults = (5.0, 8.0, 4, 12.0)  # current optimized small params
    combos_p1 = list(product(
        CONSOLIDATION_THRESHOLDS, COOLING_PERIODS,
        MICRO_CONFIRMS, MICRO_TARGETS, MICRO_LEVERAGES, MICRO_SL,
    ))
    print(f"Phase 1: {len(combos_p1)} combinations")

    results = []
    t1 = time.perf_counter()
    for i, (cons, cool, mc, mt, mlv, msl) in enumerate(combos_p1, 1):
        if i % 200 == 0:
            elapsed = time.perf_counter() - t1
            eta = elapsed / i * (len(combos_p1) - i)
            print(f"  {i}/{len(combos_p1)}  ETA: {eta:.0f}s", flush=True)
        try:
            levels = make_levels(mc, mt, mlv, msl, *small_defaults)
            engine = make_engine(cons, cool, levels, candles_1h, candles_5m_idx, daily_idx)
            m = engine.run(SYMBOL)
            results.append({
                "consolidation": cons, "cooling": cool,
                "micro_confirm": mc, "micro_target": mt,
                "micro_leverage": mlv, "micro_sl": msl,
                "small_confirm": small_defaults[0], "small_target": small_defaults[1],
                "small_leverage": small_defaults[2], "small_sl": small_defaults[3],
                "return_pct": m.total_return_pct,
                "win_rate": m.win_rate * 100,
                "active_trades": m.active_trades,
                "max_dd": m.max_drawdown_pct,
                "final_capital": m.final_capital,
            })
        except Exception:
            pass

    results.sort(key=lambda x: x["return_pct"], reverse=True)
    print(f"\nPhase 1 done in {time.perf_counter()-t1:.1f}s")

    # Phase 2: sweep small params on top 20
    top20 = results[:20]
    small_combos = list(product(SMALL_CONFIRMS, SMALL_TARGETS, SMALL_LEVERAGES, SMALL_SL))
    total_p2 = len(top20) * len(small_combos)
    print(f"\nPhase 2: {len(top20)} × {len(small_combos)} = {total_p2} combinations")

    phase2 = []
    t2 = time.perf_counter()
    for i, (base, (sc, st, slv, ssl)) in enumerate(product(top20, small_combos), 1):
        if i % 500 == 0:
            elapsed = time.perf_counter() - t2
            eta = elapsed / i * (total_p2 - i)
            print(f"  {i}/{total_p2}  ETA: {eta:.0f}s", flush=True)
        try:
            levels = make_levels(
                base["micro_confirm"], base["micro_target"],
                base["micro_leverage"], base["micro_sl"],
                sc, st, slv, ssl,
            )
            engine = make_engine(base["consolidation"], base["cooling"],
                                 levels, candles_1h, candles_5m_idx, daily_idx)
            m = engine.run(SYMBOL)
            phase2.append({**base, "small_confirm": sc, "small_target": st,
                           "small_leverage": slv, "small_sl": ssl,
                           "return_pct": m.total_return_pct,
                           "win_rate": m.win_rate * 100,
                           "active_trades": m.active_trades,
                           "max_dd": m.max_drawdown_pct,
                           "final_capital": m.final_capital})
        except Exception:
            pass

    print(f"Phase 2 done in {time.perf_counter()-t2:.1f}s")

    all_results = results + phase2
    all_results.sort(key=lambda x: x["return_pct"], reverse=True)

    # Print top 20
    print("\n" + "=" * 110)
    print("TOP 20 RESULTS  (sorted by Return%)")
    print("=" * 110)
    print(f"{'#':>3}  {'Return%':>8}  {'WinRate':>7}  {'Trades':>6}  {'MaxDD%':>7}  "
          f"{'Cons':>5}  {'Cool':>4}  "
          f"{'mC':>5}  {'mT':>5}  {'mLv':>4}  {'mSL':>5}  "
          f"{'sC':>5}  {'sT':>5}  {'sLv':>4}  {'sSL':>5}")
    print("-" * 110)
    for rank, r in enumerate(all_results[:20], 1):
        print(
            f"{rank:>3}  {r['return_pct']:>8.1f}%  {r['win_rate']:>6.1f}%  "
            f"{r['active_trades']:>6}  {r['max_dd']:>6.1f}%  "
            f"{r['consolidation']:>5.1f}  {r['cooling']:>4}  "
            f"{r['micro_confirm']:>5.1f}  {r['micro_target']:>5.1f}  "
            f"{r['micro_leverage']:>4}  {r['micro_sl']:>5.1f}  "
            f"{r['small_confirm']:>5.1f}  {r['small_target']:>5.1f}  "
            f"{r['small_leverage']:>4}  {r['small_sl']:>5.1f}"
        )

    # Save CSV
    os.makedirs("reports", exist_ok=True)
    out_path = "reports/sol_optimize_results.csv"
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=all_results[0].keys())
        writer.writeheader()
        writer.writerows(all_results)
    print(f"\nFull results saved to: {out_path}")

    # Best result
    best = all_results[0]
    print("\n" + "=" * 60)
    print("BEST PARAMETERS:")
    print("=" * 60)
    print(f"  Return:              {best['return_pct']:.1f}%")
    print(f"  Win Rate:            {best['win_rate']:.1f}%")
    print(f"  Active Trades:       {best['active_trades']}")
    print(f"  Max Drawdown:        {best['max_dd']:.1f}%")
    print(f"  Final Capital:       ${best['final_capital']:,.2f}")
    print(f"\n  consolidation_threshold: {best['consolidation']}")
    print(f"  cooling_period_hours:    {best['cooling']}")
    print(f"\n  micro:  confirm={best['micro_confirm']}%  target={best['micro_target']}%  "
          f"leverage={best['micro_leverage']}x  sl={best['micro_sl']}%")
    print(f"  small:  confirm={best['small_confirm']}%  target={best['small_target']}%  "
          f"leverage={best['small_leverage']}x  sl={best['small_sl']}%")
    print(f"\nTotal time: {time.perf_counter()-t0:.1f}s")


if __name__ == "__main__":
    main()
