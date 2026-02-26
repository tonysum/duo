"""Engine V2 — Modular amplitude backtest engine.

Modules:
    data_feed  — DB access layer (1h/5m/daily/weekly candles)
    execution  — Order matching simulation (entry confirmation, TP/SL)
    account    — Capital tracking and PnL settlement
    runner     — Orchestrates the full backtest loop

Entry points:
    btc_backtest.py — BTC swing-detection model CLI
"""

from .runner import Runner
from .account import Account
from .execution import Execution
from .data_feed import DataFeed

__all__ = ["Runner", "Account", "Execution", "DataFeed"]
