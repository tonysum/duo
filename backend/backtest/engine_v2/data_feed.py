"""DataFeed — DB access layer for engine_v2.

Provides 1h, 5m, daily, and weekly candle data from PostgreSQL.
All logic extracted from AmplitudeEngine._load_*  / _get_* methods.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from .strategies import Candle

logger = logging.getLogger(__name__)

class DataFeed:
    """Fetches K-line data from PostgreSQL for a given symbol.

    Args:
        db: An open database connection (from get_postgres_db()).
    """

    def __init__(self, db) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # 1h candles
    # ------------------------------------------------------------------

    def load_1h(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[Candle]:
        """Return all 1h candles for *symbol* in [start, end]."""
        table = f"K1h{symbol.upper()}"
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT open_time, open, high, low, close, volume '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time <= %s '
                    f'ORDER BY open_time',
                    [start_ms, end_ms],
                )
                rows = cur.fetchall()
            return [
                Candle(
                    open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                    volume=float(r[5]) if r[5] is not None else 0.0,
                )
                for r in rows
            ]
        except Exception as e:
            logger.warning("Failed to load 1h candles for %s: %s", symbol, e)
            return []

    # ------------------------------------------------------------------
    # 5m candles
    # ------------------------------------------------------------------

    def load_5m(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[Candle]:
        """Return all 5m candles for *symbol* in [start, end]."""
        table = f"K5m{symbol.upper()}"
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT open_time, open, high, low, close '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time <= %s '
                    f'ORDER BY open_time',
                    [start_ms, end_ms],
                )
                rows = cur.fetchall()
            return [
                Candle(
                    open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                )
                for r in rows
            ]
        except Exception as e:
            logger.warning("Failed to load 5m candles for %s: %s", symbol, e)
            return []

    # ------------------------------------------------------------------
    # Daily amplitude (BTC model)
    # ------------------------------------------------------------------

    def load_daily_amp(self, symbol: str, dt: datetime) -> Optional[float]:
        """Return (high-low)/low*100 for the daily candle containing *dt*."""
        table = f"K1d{symbol.upper()}"
        day_start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        day_start_ms = int(day_start.timestamp() * 1000)
        day_end_ms = day_start_ms + 86_400_000
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT (high - low) / low * 100 '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time < %s '
                    f'LIMIT 1',
                    [day_start_ms, day_end_ms],
                )
                row = cur.fetchone()
            return float(row[0]) if row and row[0] is not None else None
        except Exception as e:
            logger.warning("Failed to load daily amplitude for %s: %s", symbol, e)
            return None

    # ------------------------------------------------------------------
    # Weekly high/low (weekly model)
    # ------------------------------------------------------------------

    def load_weekly_high_low(
        self,
        symbol: str,
        dt: datetime,
        lookback_days: int = 7,
    ) -> Optional[tuple[float, float]]:
        """Return (max_high, min_low) for the *lookback_days* days before *dt*."""
        table = f"K1d{symbol.upper()}"
        end_ms = int(
            dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
        )
        start_ms = end_ms - lookback_days * 86_400_000
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT MAX(high), MIN(low) '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time < %s',
                    [start_ms, end_ms],
                )
                row = cur.fetchone()
            if row and row[0] is not None and row[1] is not None:
                return float(row[0]), float(row[1])
        except Exception as e:
            logger.warning("Failed to load weekly high/low for %s: %s", symbol, e)
        return None
