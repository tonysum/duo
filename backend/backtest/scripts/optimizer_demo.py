"""optimizer_demo.py — unified optimizer CLI.

Supports both generic (BacktestEngine) strategies and Amplitude (engine_v2).

Grid search:
::

    python -m backend.backtest.scripts.optimizer_demo \\
        --strategy Amplitude --symbol ETHUSDT \\
        --start 2025-01-01 --end 2025-09-30 \\
        --mode grid --out reports/eth_amp.csv

    python -m backend.backtest.scripts.optimizer_demo \\
        --strategy MACross --symbol ETHUSDT \\
        --start 2025-01-01 --end 2025-11-30 --mode grid

Walk-forward:
::

    python -m backend.backtest.scripts.optimizer_demo \\
        --strategy Amplitude --symbol ETHUSDT \\
        --train-start 2025-01-01 --train-end 2025-09-30 \\
        --test-start  2025-10-01 --test-end  2025-12-31 \\
        --mode walkforward --top-n 10

Custom param grid (JSON override):
::

    --param-space '{"cooling_period_hours":[5,10,24],"consolidation_threshold":[1.0,1.5]}'
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
from datetime import datetime, timezone

# ── Strategy registry ─────────────────────────────────────────────────────
# "Amplitude" is handled specially (no BacktestEngine, uses AmplitudeGridSearch)
_AMPLITUDE_KEY = "Amplitude"

_STRATEGY_REGISTRY = {
    "MACross": "backend.backtest.strategies.examples.ma_cross.MACrossStrategy",
    # Register more strategies:
    # "MyStrat": "my_package.my_module.MyStrategy",
}


def _resolve_strategy(name: str):
    """Import and return a Strategy class by short name or dotted path."""
    dotted = _STRATEGY_REGISTRY.get(name, name)
    parts  = dotted.rsplit(".", 1)
    if len(parts) != 2:
        raise ImportError(f"Cannot resolve strategy {name!r}")
    module = importlib.import_module(parts[0])
    return getattr(module, parts[1])


def _build_postgres_feed():
    """Build a lightweight PostgresDataFeed that bypasses polars."""
    from backend.data.postgres import get_postgres_db
    from backend.backtest.engine_v2.data_feed import DataFeed as V2DataFeed
    from backend.backtest.core.bar import Bar

    class _PgFeed:
        def __init__(self):
            self._db = get_postgres_db()
            self._db.connect()
            self._v2 = V2DataFeed(self._db)

        def load(self, symbol, start, end, timeframe="1h"):
            candles = self._v2.load_1h(symbol, start, end) if timeframe == "1h" \
                      else self._v2.load_5m(symbol, start, end)
            return [Bar(symbol=symbol, timeframe=timeframe, timestamp=c.open_time,
                        open=c.open, high=c.high, low=c.low,
                        close=c.close, volume=c.volume) for c in candles]

        def available_symbols(self):
            return []

    return _PgFeed()


def main() -> None:
    available = ", ".join([_AMPLITUDE_KEY] + list(_STRATEGY_REGISTRY))
    parser = argparse.ArgumentParser(
        description="Backtesting optimizer — Amplitude & generic strategies",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"Available strategies: {available}",
    )
    parser.add_argument("--strategy",     required=True,
                        help="Strategy name (e.g. Amplitude, MACross) or dotted path")
    parser.add_argument("--symbol",       default="ETHUSDT")
    parser.add_argument("--mode",         choices=["grid", "walkforward"], default="grid")
    parser.add_argument("--start",        default="2025-01-01",
                        help="Grid: start date.  WF: train start date (YYYY-MM-DD)")
    parser.add_argument("--end",          default=None,
                        help="Grid: end date.  WF: train end date")
    parser.add_argument("--train-start",  default=None)
    parser.add_argument("--train-end",    default=None)
    parser.add_argument("--test-start",   default=None)
    parser.add_argument("--test-end",     default=None)
    parser.add_argument("--top-n",        type=int, default=10)
    parser.add_argument("--capital",      type=float, default=10_000.0)
    parser.add_argument("--timeframe",    default="1h",
                        help="Timeframe for generic strategies (ignored for Amplitude)")
    parser.add_argument("--out",          default=None,
                        help="Save CSV results to this path")
    parser.add_argument("--param-space",  default=None,
                        help='JSON param override, e.g. \'{"cooling_period_hours":[5,10]}\'')
    parser.add_argument("--quiet",        action="store_true")

    args = parser.parse_args()
    tz   = timezone.utc

    def _dt(s: str | None) -> datetime | None:
        return datetime.fromisoformat(s).replace(tzinfo=tz) if s else None

    param_overrides = json.loads(args.param_space) if args.param_space else None
    is_amplitude    = (args.strategy == _AMPLITUDE_KEY)

    # ── Amplitude path ────────────────────────────────────────────────────
    if is_amplitude:
        from backend.backtest.optimizer import AmplitudeGridSearch, AmplitudeWalkForward

        if args.mode == "grid":
            start = _dt(args.start)
            end   = _dt(args.end) or datetime.now(tz=tz)
            opt   = AmplitudeGridSearch(
                symbol          = args.symbol,
                start           = start,
                end             = end,
                initial_capital = args.capital,
                **(param_overrides or {}),   # cooling_values/consol_values/lookback_values
                verbose         = not args.quiet,
            )
            # If param_overrides contains list values, pass them correctly
            if param_overrides:
                opt = AmplitudeGridSearch(
                    symbol            = args.symbol,
                    start             = start,
                    end               = end,
                    initial_capital   = args.capital,
                    cooling_values    = param_overrides.get("cooling_period_hours"),
                    consol_values     = param_overrides.get("consolidation_threshold"),
                    lookback_values   = param_overrides.get("weekly_lookback_days"),
                    verbose           = not args.quiet,
                )
            results = opt.run()
            opt.print_top(results, n=args.top_n)
            if args.out:
                from backend.backtest.optimizer import GridSearchOptimizer
                GridSearchOptimizer.save_csv(results, args.out)

        elif args.mode == "walkforward":
            train_s = _dt(args.train_start or args.start)
            train_e = _dt(args.train_end   or args.end)
            test_s  = _dt(args.test_start)
            test_e  = _dt(args.test_end)

            if not train_e or not test_s:
                print("Walk-forward requires --train-end and --test-start")
                sys.exit(1)

            wf_kwargs = {}
            if param_overrides:
                wf_kwargs = {
                    "cooling_values":  param_overrides.get("cooling_period_hours"),
                    "consol_values":   param_overrides.get("consolidation_threshold"),
                    "lookback_values": param_overrides.get("weekly_lookback_days"),
                }
            AmplitudeWalkForward(
                symbol          = args.symbol,
                train_start     = train_s,
                train_end       = train_e,
                test_start      = test_s,
                test_end        = test_e,
                initial_capital = args.capital,
                top_n           = args.top_n,
                verbose         = not args.quiet,
                **wf_kwargs,
            ).run()
        return

    # ── Generic strategy path ─────────────────────────────────────────────
    strategy_cls = _resolve_strategy(args.strategy)
    feed         = _build_postgres_feed()

    if args.mode == "grid":
        from backend.backtest.optimizer import GridSearchOptimizer
        start = _dt(args.start)
        end   = _dt(args.end) or datetime.now(tz=tz)
        opt   = GridSearchOptimizer(
            strategy_cls    = strategy_cls,
            feed            = feed,
            symbol          = args.symbol,
            start           = start,
            end             = end,
            initial_capital = args.capital,
            timeframe       = args.timeframe,
            param_overrides = param_overrides,
            verbose         = not args.quiet,
        )
        results = opt.run()
        opt.print_top(results, n=args.top_n)
        if args.out:
            GridSearchOptimizer.save_csv(results, args.out)

    elif args.mode == "walkforward":
        from backend.backtest.optimizer import WalkForwardOptimizer
        train_s = _dt(args.train_start or args.start)
        train_e = _dt(args.train_end   or args.end)
        test_s  = _dt(args.test_start)
        test_e  = _dt(args.test_end) or datetime.now(tz=tz)

        if not train_e or not test_s:
            print("Walk-forward requires --train-end and --test-start")
            sys.exit(1)

        WalkForwardOptimizer(
            strategy_cls    = strategy_cls,
            feed            = feed,
            symbol          = args.symbol,
            train_start     = train_s,
            train_end       = train_e,
            test_start      = test_s,
            test_end        = test_e,
            initial_capital = args.capital,
            timeframe       = args.timeframe,
            top_n           = args.top_n,
            param_overrides = param_overrides,
            verbose         = not args.quiet,
        ).run()


if __name__ == "__main__":
    main()
