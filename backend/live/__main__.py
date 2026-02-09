"""CLI entry point for the paper trading module.

Usage:
    python -m backend.live                  # Start paper trading
    python -m backend.live --verbose        # Start with verbose output
    python -m backend.live status           # Show current positions
    python -m backend.live trades           # Show recent trades
    python -m backend.live trades --limit 50
    python -m backend.live signals          # Show signal history
"""

import argparse
import asyncio
import logging
import sys

from backend.live.live_config import LiveTradingConfig
from backend.live.paper_trader import PaperTrader, print_signals, print_status, print_trades


def main():
    parser = argparse.ArgumentParser(
        prog="python -m backend.live",
        description="Surge Short V2 Paper Trading System",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "status", "trades", "signals"],
        help="Command: run (default), status, trades, signals",
    )
    parser.add_argument("--verbose", "-v", action="store_true", default=True)
    parser.add_argument("--db", default="data/paper_trades.db", help="Paper trades DB path")
    parser.add_argument("--limit", type=int, default=20, help="Max trades to show")

    # Strategy overrides
    parser.add_argument("--capital", type=float, help="Initial capital")
    parser.add_argument("--leverage", type=int, help="Leverage multiplier")
    parser.add_argument("--threshold", type=float, help="Surge threshold")
    parser.add_argument("--scan-interval", type=int, help="Scan interval (seconds)")
    parser.add_argument("--monitor-interval", type=int, help="Monitor interval (seconds)")

    args = parser.parse_args()

    # Build config with overrides
    config = LiveTradingConfig(paper_db_path=args.db)
    if args.capital:
        from decimal import Decimal
        config.initial_capital = Decimal(str(args.capital))
    if args.leverage:
        config.leverage = args.leverage
    if args.threshold:
        config.surge_threshold = args.threshold
    if args.scan_interval:
        config.scan_interval_seconds = args.scan_interval
    if args.monitor_interval:
        config.monitor_interval_seconds = args.monitor_interval

    # Configure logging
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if args.command == "status":
        print_status(config)
    elif args.command == "trades":
        print_trades(config, limit=args.limit)
    elif args.command == "signals":
        print_signals(config, limit=args.limit)
    elif args.command == "run":
        trader = PaperTrader(config=config, verbose=args.verbose)
        try:
            asyncio.run(trader.start())
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
