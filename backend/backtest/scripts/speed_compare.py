"""speed_compare.py — compare VectorizedEngine vs BacktestEngine performance.

Usage
-----
::

    cd /Users/tony/Documents/crypto/duo
    python -m backend.backtest.scripts.speed_compare \\
        --symbol ETHUSDT --start 2025-01-01 --end 2026-01-01

Expected: VectorizedEngine is 50-500x faster.
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone

_UTC = timezone.utc


class _MACrossVectorized:
    def __init__(self, fast=10, slow=50):
        self.fast = fast
        self.slow = slow

    def generate_signals(self, df):
        import pandas as pd
        fast_ma = df["close"].rolling(self.fast).mean()
        slow_ma = df["close"].rolling(self.slow).mean()
        cross_up   = (fast_ma > slow_ma) & (fast_ma.shift(1) <= slow_ma.shift(1))
        cross_down = (fast_ma < slow_ma) & (fast_ma.shift(1) >= slow_ma.shift(1))
        sig = pd.Series(0, index=df.index, dtype="int8")
        sig[cross_up]   = 1
        sig[cross_down] = -1
        return sig

    @classmethod
    def param_space(cls):
        return {"fast": [5, 10, 20], "slow": [30, 50, 100]}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Speed comparison: VectorizedEngine vs BacktestEngine"
    )
    parser.add_argument("--symbol",     default="ETHUSDT")
    parser.add_argument("--start",      default="2025-01-01")
    parser.add_argument("--end",        default="2026-01-01")
    parser.add_argument("--fast",       type=int, default=10)
    parser.add_argument("--slow",       type=int, default=50)
    parser.add_argument("--repeat",     type=int, default=5,
                        help="Number of repeats for timing (default: 5)")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=_UTC)
    end   = datetime.fromisoformat(args.end).replace(tzinfo=_UTC)

    # ── Shared: load data once ─────────────────────────────────────────
    from backend.data.postgres import get_postgres_db
    from backend.backtest.engine_v2.data_feed import DataFeed as V2Feed
    from backend.backtest.core.bar import Bar

    db = get_postgres_db()
    db.connect()
    v2feed = V2Feed(db)

    print(f"\nLoading {args.symbol} bars …", end=" ", flush=True)
    raw_1h = v2feed.load_1h(args.symbol, start, end)
    bars   = [Bar(symbol=args.symbol, timeframe="1h",
                  timestamp=c.open_time, open=c.open, high=c.high,
                  low=c.low, close=c.close, volume=c.volume)
              for c in raw_1h]
    print(f"{len(bars)} bars loaded ✓\n")

    class _StaticFeed:
        def load(self, *a, **kw):
            return bars
        def available_symbols(self):
            return [args.symbol]

    feed = _StaticFeed()

    # ── BacktestEngine timing ──────────────────────────────────────────
    from backend.backtest.core.engine import BacktestEngine
    from backend.backtest.core.account import Account
    from backend.backtest.brokers.ohlc_broker import OHLCBroker
    from backend.backtest.strategies.examples.ma_cross import MACrossStrategy

    bar_times = []
    for i in range(args.repeat):
        t0 = time.perf_counter()
        engine = BacktestEngine(
            feed=feed, strategy=MACrossStrategy(fast=args.fast, slow=args.slow),
            broker=OHLCBroker(), account=Account(10_000.0),
        )
        result_bar = engine.run(args.symbol, start, end)
        bar_times.append(time.perf_counter() - t0)

    bar_avg = sum(bar_times) / len(bar_times)

    # ── VectorizedEngine timing ────────────────────────────────────────
    from backend.backtest.core.vectorized_engine import VectorizedEngine

    vec_times = []
    for i in range(args.repeat):
        t0 = time.perf_counter()
        result_vec = VectorizedEngine(
            feed=feed,
            strategy=_MACrossVectorized(fast=args.fast, slow=args.slow),
            symbol=args.symbol,
            initial_capital=10_000.0,
        ).run(start, end)
        vec_times.append(time.perf_counter() - t0)

    vec_avg = sum(vec_times) / len(vec_times)
    speedup = bar_avg / vec_avg if vec_avg > 0 else float("inf")

    # ── Report ─────────────────────────────────────────────────────────
    print(f"{'='*56}")
    print(f"  Speed Comparison  —  {args.symbol}  (fast={args.fast} slow={args.slow})")
    print(f"  Period: {args.start} → {args.end}    Bars: {len(bars)}")
    print(f"{'='*56}")
    print(f"  BacktestEngine   (bar-by-bar): {bar_avg*1000:.1f} ms avg  "
          f"trades={len(result_bar.trades)}")
    print(f"  VectorizedEngine (pandas):     {vec_avg*1000:.1f} ms avg  "
          f"trades={len(result_vec.trades)}")
    print(f"  Speedup: {speedup:.0f}×")
    print(f"{'='*56}\n")

    print("  Return comparison (may differ due to fill model):")
    print(f"    BacktestEngine : {result_bar.total_return_pct:+.2f}%")
    print(f"    Vectorized     : {result_vec.total_return_pct:+.2f}%")


if __name__ == "__main__":
    main()
