"""Backtest Platform — core interfaces.

Usage:
    from backend.backtest.core import Bar, Order, Trade, Strategy, DataFeed, Broker
    from backend.backtest.core import BacktestEngine, RunResult
"""
from .bar import Bar
from .order import Order, Trade, Side, OrderType
from .account import Account, AccountView
from .strategy import Strategy, BacktestContext
from .feed import DataFeed
from .broker import Broker, FillResult
from .result import RunResult, TradeRecord
from .engine import BacktestEngine

__all__ = [
    "Bar", "Order", "Trade", "Side", "OrderType",
    "Account", "AccountView",
    "Strategy", "BacktestContext",
    "DataFeed",
    "Broker", "FillResult",
    "RunResult", "TradeRecord",
    "BacktestEngine",
]
