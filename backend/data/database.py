"""Database layer for OHLCV data storage using DuckDB.

DuckDB is chosen for:
- Columnar storage optimized for time-series analytics
- Fast aggregations and window functions
- Zero-config embedded database
- Excellent Polars/Pandas integration
"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterator

import duckdb
import polars as pl
from pydantic import BaseModel, Field

from backend.core.models import OHLCV, Timeframe


class DatabaseConfig(BaseModel):
    """Database configuration."""
    
    path: Path = Field(default=Path("data/duo.duckdb"), description="Database file path")
    read_only: bool = Field(default=False, description="Open in read-only mode")

    model_config = {"arbitrary_types_allowed": True}


class Database:
    """DuckDB database manager for OHLCV data.
    
    Provides efficient storage and retrieval of candlestick data
    with support for Polars DataFrames.
    """
    
    def __init__(self, config: DatabaseConfig | None = None):
        self.config = config or DatabaseConfig()
        self._conn: duckdb.DuckDBPyConnection | None = None

    def connect(self) -> "Database":
        """Establish database connection."""
        self.config.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = duckdb.connect(
            str(self.config.path),
            read_only=self.config.read_only,
        )
        self._init_schema()
        return self

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "Database":
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        """Get active connection."""
        if not self._conn:
            raise RuntimeError("Database not connected. Call connect() first.")
        return self._conn

    def _init_schema(self) -> None:
        """Initialize database schema."""
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS ohlcv (
                symbol VARCHAR NOT NULL,
                timeframe VARCHAR NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                open DOUBLE NOT NULL,
                high DOUBLE NOT NULL,
                low DOUBLE NOT NULL,
                close DOUBLE NOT NULL,
                volume DOUBLE NOT NULL,
                quote_volume DOUBLE,
                trades INTEGER,
                PRIMARY KEY (symbol, timeframe, timestamp)
            )
        """)
        
        # Create index for common queries
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol_tf_ts 
            ON ohlcv (symbol, timeframe, timestamp)
        """)

        # Metadata table for tracking data ranges
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS data_metadata (
                symbol VARCHAR NOT NULL,
                timeframe VARCHAR NOT NULL,
                first_timestamp TIMESTAMP NOT NULL,
                last_timestamp TIMESTAMP NOT NULL,
                row_count BIGINT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (symbol, timeframe)
            )
        """)

    def insert_ohlcv(self, candles: list[OHLCV]) -> int:
        """Insert OHLCV candles, ignoring duplicates.
        
        Args:
            candles: List of OHLCV objects to insert
            
        Returns:
            Number of rows inserted
        """
        if not candles:
            return 0

        # Convert to list of tuples
        rows = [
            (
                c.symbol,
                c.timeframe.value,
                c.timestamp,
                float(c.open),
                float(c.high),
                float(c.low),
                float(c.close),
                float(c.volume),
                float(c.quote_volume) if c.quote_volume else None,
                c.trades,
            )
            for c in candles
        ]

        # Use INSERT OR IGNORE for deduplication
        self.conn.executemany("""
            INSERT OR IGNORE INTO ohlcv 
            (symbol, timeframe, timestamp, open, high, low, close, volume, quote_volume, trades)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

        # Update metadata
        first = candles[0]
        self._update_metadata(first.symbol, first.timeframe)

        return len(rows)

    def insert_ohlcv_df(self, df: pl.DataFrame, symbol: str, timeframe: Timeframe) -> int:
        """Insert OHLCV data from Polars DataFrame.
        
        Expected columns: timestamp, open, high, low, close, volume, quote_volume, trades
        
        Args:
            df: Polars DataFrame with OHLCV data
            symbol: Trading pair symbol
            timeframe: Candle timeframe
            
        Returns:
            Number of rows inserted
        """
        if df.is_empty():
            return 0

        # Add symbol and timeframe columns
        df = df.with_columns([
            pl.lit(symbol).alias("symbol"),
            pl.lit(timeframe.value).alias("timeframe"),
        ])

        # Select and order columns
        df = df.select([
            "symbol", "timeframe", "timestamp", "open", "high", 
            "low", "close", "volume", "quote_volume", "trades"
        ])

        # Insert using DuckDB's Polars integration
        self.conn.execute("""
            INSERT OR IGNORE INTO ohlcv 
            SELECT * FROM df
        """)

        self._update_metadata(symbol, timeframe)
        return len(df)

    def _update_metadata(self, symbol: str, timeframe: Timeframe) -> None:
        """Update data metadata for a symbol/timeframe."""
        self.conn.execute("""
            INSERT OR REPLACE INTO data_metadata (symbol, timeframe, first_timestamp, last_timestamp, row_count)
            SELECT 
                symbol,
                timeframe,
                MIN(timestamp) as first_timestamp,
                MAX(timestamp) as last_timestamp,
                COUNT(*) as row_count
            FROM ohlcv
            WHERE symbol = ? AND timeframe = ?
            GROUP BY symbol, timeframe
        """, [symbol, timeframe.value])

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
    ) -> pl.DataFrame:
        """Retrieve OHLCV data as Polars DataFrame.
        
        Args:
            symbol: Trading pair symbol
            timeframe: Candle timeframe
            start: Start timestamp (inclusive)
            end: End timestamp (inclusive)
            limit: Maximum number of rows
            
        Returns:
            Polars DataFrame with OHLCV data
        """
        query = """
            SELECT timestamp, open, high, low, close, volume, quote_volume, trades
            FROM ohlcv
            WHERE symbol = ? AND timeframe = ?
        """
        params: list = [symbol, timeframe.value]

        if start:
            query += " AND timestamp >= ?"
            params.append(start)
        if end:
            query += " AND timestamp <= ?"
            params.append(end)

        query += " ORDER BY timestamp ASC"

        if limit:
            query += f" LIMIT {limit}"

        return self.conn.execute(query, params).pl()

    def get_ohlcv_iter(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime | None = None,
        end: datetime | None = None,
        batch_size: int = 10000,
    ) -> Iterator[pl.DataFrame]:
        """Iterate over OHLCV data in batches.
        
        Useful for processing large datasets without loading everything into memory.
        """
        offset = 0
        while True:
            query = """
                SELECT timestamp, open, high, low, close, volume, quote_volume, trades
                FROM ohlcv
                WHERE symbol = ? AND timeframe = ?
            """
            params: list = [symbol, timeframe.value]

            if start:
                query += " AND timestamp >= ?"
                params.append(start)
            if end:
                query += " AND timestamp <= ?"
                params.append(end)

            query += f" ORDER BY timestamp ASC LIMIT {batch_size} OFFSET {offset}"

            df = self.conn.execute(query, params).pl()
            if df.is_empty():
                break

            yield df
            offset += batch_size

    def get_symbols(self) -> list[str]:
        """Get list of all symbols in database."""
        result = self.conn.execute("""
            SELECT DISTINCT symbol FROM ohlcv ORDER BY symbol
        """).fetchall()
        return [row[0] for row in result]

    def get_timeframes(self, symbol: str) -> list[Timeframe]:
        """Get available timeframes for a symbol."""
        result = self.conn.execute("""
            SELECT DISTINCT timeframe FROM ohlcv 
            WHERE symbol = ? 
            ORDER BY timeframe
        """, [symbol]).fetchall()
        return [Timeframe(row[0]) for row in result]

    def get_data_range(self, symbol: str, timeframe: Timeframe) -> tuple[datetime, datetime] | None:
        """Get the time range of available data."""
        result = self.conn.execute("""
            SELECT first_timestamp, last_timestamp 
            FROM data_metadata
            WHERE symbol = ? AND timeframe = ?
        """, [symbol, timeframe.value]).fetchone()
        
        if result:
            return result[0], result[1]
        return None

    def get_row_count(self, symbol: str | None = None, timeframe: Timeframe | None = None) -> int:
        """Get row count, optionally filtered by symbol/timeframe."""
        query = "SELECT COUNT(*) FROM ohlcv"
        params = []
        
        conditions = []
        if symbol:
            conditions.append("symbol = ?")
            params.append(symbol)
        if timeframe:
            conditions.append("timeframe = ?")
            params.append(timeframe.value)
        
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        
        row = self.conn.execute(query, params).fetchone()
        return row[0] if row else 0

    def vacuum(self) -> None:
        """Optimize database storage."""
        self.conn.execute("VACUUM")

    def export_parquet(self, path: Path, symbol: str, timeframe: Timeframe) -> None:
        """Export data to Parquet file."""
        self.conn.execute(f"""
            COPY (
                SELECT * FROM ohlcv 
                WHERE symbol = '{symbol}' AND timeframe = '{timeframe.value}'
                ORDER BY timestamp
            ) TO '{path}' (FORMAT PARQUET)
        """)

    def import_parquet(self, path: Path) -> int:
        """Import data from Parquet file."""
        self.conn.execute(f"""
            INSERT OR IGNORE INTO ohlcv 
            SELECT * FROM read_parquet('{path}')
        """)
        # DuckDB doesn't return row count from INSERT, count manually
        return 0
