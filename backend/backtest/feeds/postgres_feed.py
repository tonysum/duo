"""PostgresDataFeed — wraps engine_v2.DataFeed to implement the platform DataFeed interface."""
from __future__ import annotations

from datetime import datetime

from ..core.bar import Bar
from ..core.feed import DataFeed


class PostgresDataFeed(DataFeed):
    """Load OHLCV bars from the existing PostgreSQL database used by engine_v2.

    This is a thin adapter so engine_v2's data layer can be used by
    any new platform strategy without code duplication.

    Usage
    -----
    ::

        from backend.backtest.feeds import PostgresDataFeed
        feed = PostgresDataFeed()  # auto-connects via get_postgres_db()
        bars = feed.load("ETHUSDT", start, end, "1h")
    """

    def __init__(self, timeframe_map: dict[str, str] | None = None) -> None:
        """
        Parameters
        ----------
        timeframe_map:
            Optional override for how platform timeframes map to DB table names.
            Default: {"1h": "1h", "1d": "1d", "5m": "5m"}
        """
        from backend.data.postgres import get_postgres_db
        from backend.backtest.engine_v2.data_feed import DataFeed as V2DataFeed

        self._db   = get_postgres_db()
        self._db.connect()
        self._v2feed = V2DataFeed(self._db)
        self._tmap = timeframe_map or {}

    # ------------------------------------------------------------------
    # DataFeed interface
    # ------------------------------------------------------------------

    def load(
        self,
        symbol:    str,
        start:     datetime,
        end:       datetime,
        timeframe: str = "1h",
    ) -> list[Bar]:
        """Load bars using the engine_v2 DataFeed and convert to platform Bar."""
        tf = self._tmap.get(timeframe, timeframe)

        if tf == "1h":
            v2_candles = self._v2feed.load_1h(symbol, start, end)
        elif tf == "5m":
            v2_candles = self._v2feed.load_5m(symbol, start, end)
        elif tf == "1d":
            # engine_v2 doesn't have a load_1d — aggregate 1h internally
            v2_candles = self._v2feed.load_1h(symbol, start, end)
            return self._aggregate_daily(symbol, v2_candles)
        else:
            raise ValueError(
                f"PostgresDataFeed: unsupported timeframe {tf!r}. "
                f"Supported: '1h', '5m', '1d'."
            )

        return [
            Bar(
                symbol    = symbol,
                timeframe = timeframe,
                timestamp = c.open_time,
                open      = c.open,
                high      = c.high,
                low       = c.low,
                close     = c.close,
                volume    = c.volume,
            )
            for c in v2_candles
        ]

    def available_symbols(self) -> list[str]:
        from backend.backtest.engine_v2.coin_config import COIN_CONFIGS
        return list(COIN_CONFIGS.keys())

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _aggregate_daily(symbol: str, candles_1h: list) -> list[Bar]:
        """Aggregate 1h candles into daily bars."""
        from collections import defaultdict
        buckets: dict[str, list] = defaultdict(list)
        for c in candles_1h:
            day = c.open_time.strftime("%Y-%m-%d")
            buckets[day].append(c)

        bars = []
        for day_str in sorted(buckets):
            group = buckets[day_str]
            bars.append(Bar(
                symbol    = symbol,
                timeframe = "1d",
                timestamp = group[0].open_time,
                open      = group[0].open,
                high      = max(c.high   for c in group),
                low       = min(c.low    for c in group),
                close     = group[-1].close,
                volume    = sum(c.volume for c in group),
            ))
        return bars

    def __del__(self) -> None:
        try:
            self._db.close()
        except Exception:
            pass
