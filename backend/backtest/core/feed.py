"""DataFeed — abstract data source, asset-class agnostic."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from .bar import Bar


class DataFeed(ABC):
    """Abstract data source for OHLCV bars.

    Implement this class to plug in any data source:
    - PostgreSQL (existing crypto history)
    - CSV files (stocks, futures, custom data)
    - Yahoo Finance / Binance REST API
    - Synthetic / random data (for testing)

    Example
    -------
    ::

        class CSVDataFeed(DataFeed):
            def __init__(self, path: str):
                self._df = pd.read_csv(path, parse_dates=["datetime"])

            def load(self, symbol, start, end, timeframe="1d"):
                mask = (self._df.datetime >= start) & (self._df.datetime <= end)
                return [Bar(symbol, timeframe, r.datetime,
                            r.open, r.high, r.low, r.close, r.volume)
                        for _, r in self._df[mask].iterrows()]
    """

    @abstractmethod
    def load(
        self,
        symbol:    str,
        start:     datetime,
        end:       datetime,
        timeframe: str = "1h",
    ) -> list[Bar]:
        """Load OHLCV bars for *symbol* in [start, end], ascending by timestamp."""
        ...

    def available_symbols(self) -> list[str]:
        """Optional: return supported symbols (used by scanners/optimisers)."""
        return []

    def has_data(
        self,
        symbol: str,
        start:  datetime,
        end:    datetime,
        min_bars: int = 50,
        timeframe: str = "1h",
    ) -> bool:
        """Quick check: does this symbol have enough data in [start, end]?"""
        try:
            bars = self.load(symbol, start, end, timeframe)
            return len(bars) >= min_bars
        except Exception:
            return False
