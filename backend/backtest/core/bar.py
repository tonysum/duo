"""Bar — universal OHLCV candle, asset-class agnostic."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Bar:
    """A single OHLCV candle for any asset class.

    Examples
    --------
    Crypto (from PostgreSQL):
        Bar("ETHUSDT", "1h", dt, 3000, 3100, 2980, 3050, 12000.5)

    Stock (from CSV / yfinance):
        Bar("AAPL", "1d", dt, 170.0, 175.0, 169.5, 174.0, 85_000_000)
    """

    symbol:    str
    timeframe: str       # "1m" | "5m" | "1h" | "4h" | "1d" | ...
    timestamp: datetime  # bar open time (UTC)
    open:      float
    high:      float
    low:       float
    close:     float
    volume:    float

    # Optional extension fields — strategies may store indicator values etc.
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    @property
    def mid(self) -> float:
        return (self.high + self.low) / 2

    @property
    def range(self) -> float:
        """High - low candle range."""
        return self.high - self.low

    @property
    def return_pct(self) -> float:
        """(close - open) / open * 100."""
        return (self.close - self.open) / self.open * 100 if self.open else 0.0

    @property
    def typical_price(self) -> float:
        """(high + low + close) / 3."""
        return (self.high + self.low + self.close) / 3

    @property
    def body_pct(self) -> float:
        """Candle body size as % of open price."""
        return abs(self.close - self.open) / self.open * 100

    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open

    def __repr__(self) -> str:  # noqa: D105
        ts = self.timestamp.strftime("%Y-%m-%d %H:%M")
        return (
            f"Bar({self.symbol} {self.timeframe} {ts} "
            f"O={self.open} H={self.high} L={self.low} C={self.close})"
        )
