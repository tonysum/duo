"""CSVDataFeed — load OHLCV bars from a CSV file.

Supports any asset class (stocks, futures, crypto, custom data).
Column names are flexible via a mapping parameter.

Supported formats (auto-detected or configured via `col_map`):
  - Yahoo Finance: Date, Open, High, Low, Close, Adj Close, Volume
  - TradingView:   time, open, high, low, close, Volume
  - Generic:       timestamp, open, high, low, close, volume

Usage
-----
::

    from backend.backtest.feeds import CSVDataFeed

    # Yahoo Finance format (auto)
    feed = CSVDataFeed("/data/AAPL.csv", symbol="AAPL", timeframe="1d")
    bars = feed.load("AAPL", start, end)

    # Custom column names
    feed = CSVDataFeed(
        "/data/btc_1h.csv",
        symbol="BTCUSD",
        timeframe="1h",
        col_map={"timestamp": "datetime", "close": "price_close"},
    )

    # Pre-process all rows on init for fast repeated loads
    feed = CSVDataFeed("/data/spy.csv", "SPY", "1d", preload=True)
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.bar import Bar
from ..core.feed import DataFeed


# ---------------------------------------------------------------------------
# Default column aliases (tried in order until a match is found)
# ---------------------------------------------------------------------------

_ALIASES: dict[str, list[str]] = {
    "timestamp": ["timestamp", "date", "datetime", "time", "Date", "Datetime", "Time"],
    "open":      ["open", "Open", "OPEN"],
    "high":      ["high", "High", "HIGH"],
    "low":       ["low", "Low", "LOW"],
    "close":     ["close", "Close", "CLOSE", "Adj Close"],
    "volume":    ["volume", "Volume", "VOLUME", "vol"],
}


def _find_col(header: list[str], field: str, overrides: dict[str, str]) -> str | None:
    """Return the actual CSV column name for a logical field."""
    if field in overrides:
        col = overrides[field]
        if col in header:
            return col
    for alias in _ALIASES.get(field, []):
        if alias in header:
            return alias
    return None


def _parse_ts(s: str) -> datetime | None:
    """Parse a timestamp string to a UTC-aware datetime."""
    s = s.strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d",       # date-only → midnight UTC
        "%d/%m/%Y",
        "%m/%d/%Y",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    # Try Unix timestamp (int or float seconds)
    try:
        ts = float(s)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except ValueError:
        pass
    return None


# ---------------------------------------------------------------------------
# Feed
# ---------------------------------------------------------------------------

class CSVDataFeed(DataFeed):
    """Load OHLCV bars from one or more CSV files.

    Parameters
    ----------
    path:
        Path to a CSV file, or a directory of CSV files (one per symbol).
    symbol:
        Symbol to tag bars with (single-file mode).
    timeframe:
        Timeframe string, e.g. "1d", "1h".
    col_map:
        Dict mapping logical field → actual CSV column name.
        Overrides auto-detection for specific columns.
    delimiter:
        CSV delimiter character (default: auto-detect comma/tab).
    preload:
        If True, parse all rows on ``__init__`` for faster repeated
        ``load()`` calls (useful when the same file is queried many times).
    """

    def __init__(
        self,
        path:       str,
        symbol:     str = "",
        timeframe:  str = "1d",
        col_map:    dict[str, str] | None = None,
        delimiter:  str | None = None,
        preload:    bool = False,
    ) -> None:
        self._path      = Path(path)
        self._symbol    = symbol.upper()
        self._timeframe = timeframe
        self._col_map   = col_map or {}
        self._delimiter = delimiter
        self._cache:    dict[str, list[Bar]] = {}   # symbol → bars (when preloaded)

        if preload:
            if self._path.is_file():
                bars = self._load_file(self._path, self._symbol)
                self._cache[self._symbol] = bars
            elif self._path.is_dir():
                for f in self._path.glob("*.csv"):
                    sym = f.stem.upper()
                    self._cache[sym] = self._load_file(f, sym)

    # ------------------------------------------------------------------
    # DataFeed interface
    # ------------------------------------------------------------------

    def load(
        self,
        symbol:    str,
        start:     datetime,
        end:       datetime,
        timeframe: str = "",
    ) -> list[Bar]:
        """Return bars for *symbol* in [start, end], ascending by timestamp."""
        symbol = symbol.upper()
        tf     = timeframe or self._timeframe

        if symbol in self._cache:
            bars = self._cache[symbol]
        else:
            csv_path = self._resolve_path(symbol)
            if csv_path is None:
                raise FileNotFoundError(
                    f"CSVDataFeed: no CSV file found for symbol {symbol!r} "
                    f"in {self._path}"
                )
            bars = self._load_file(csv_path, symbol, tf)

        # Filter by date range
        filtered = [
            b for b in bars
            if start <= b.timestamp <= end
        ]
        return filtered

    def available_symbols(self) -> list[str]:
        if self._path.is_dir():
            return [f.stem.upper() for f in sorted(self._path.glob("*.csv"))]
        return [self._symbol] if self._symbol else []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_path(self, symbol: str) -> Path | None:
        """Find the CSV file for *symbol*."""
        if self._path.is_file():
            return self._path
        if self._path.is_dir():
            for candidate in [
                self._path / f"{symbol}.csv",
                self._path / f"{symbol.lower()}.csv",
                self._path / f"{symbol.upper()}.csv",
            ]:
                if candidate.exists():
                    return candidate
        return None

    def _load_file(self, path: Path, symbol: str, timeframe: str | None = None) -> list[Bar]:
        """Parse a CSV file into a sorted list of Bars."""
        tf = timeframe or self._timeframe

        with open(path, encoding="utf-8-sig", newline="") as f:
            # Auto-detect delimiter
            sample = f.read(4096)
            f.seek(0)
            delim = self._delimiter
            if delim is None:
                delim = "\t" if sample.count("\t") > sample.count(",") else ","
            reader = csv.DictReader(f, delimiter=delim)
            header = reader.fieldnames or []

            # Map columns once
            col = {
                field: _find_col(list(header), field, self._col_map)
                for field in ("timestamp", "open", "high", "low", "close", "volume")
            }
            if col["timestamp"] is None or col["close"] is None:
                raise ValueError(
                    f"CSVDataFeed: cannot find timestamp/close columns in {path}. "
                    f"Columns found: {header}. Use col_map to specify."
                )

            bars: list[Bar] = []
            for row in reader:
                ts = _parse_ts(row.get(col["timestamp"], ""))
                if ts is None:
                    continue
                try:
                    close = float(row[col["close"]])
                    open_ = float(row[col["open"]])  if col["open"]   else close
                    high  = float(row[col["high"]])  if col["high"]   else close
                    low   = float(row[col["low"]])   if col["low"]    else close
                    vol   = float(row[col["volume"]]) if col["volume"] else 0.0
                except (ValueError, TypeError):
                    continue

                bars.append(Bar(
                    symbol    = symbol,
                    timeframe = tf,
                    timestamp = ts,
                    open      = open_,
                    high      = max(open_, high, close),  # ensure OHLC consistency
                    low       = min(open_, low,  close),
                    close     = close,
                    volume    = vol,
                ))

        bars.sort(key=lambda b: b.timestamp)
        return bars
