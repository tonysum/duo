"""PostgreSQL database connection for historical market data.

Connects to local PostgreSQL server for faster backtest data loading.

Table naming convention: K{timeframe}{symbol}
  - K4hBTCUSDT = 4-hour BTCUSDT candles
  - K1hETHUSDT = 1-hour ETHUSDT candles
  - K15mSOLUSDT = 15-minute SOLUSDT candles
"""

import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from contextlib import contextmanager

import polars as pl
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load environment variables
load_dotenv()


# Timeframe mapping: CLI format -> DB format
TIMEFRAME_MAP = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "6h": "6h",
    "8h": "8h",
    "12h": "12h",
    "1d": "1d",
    "3d": "3d",
    "1w": "1w",
    "1M": "1M",
}


class PostgresConfig(BaseModel):
    """PostgreSQL connection configuration."""
    
    host: str = Field(default_factory=lambda: os.getenv("PG_HOST", "localhost"))
    port: int = Field(default_factory=lambda: int(os.getenv("PG_PORT", "5432")))
    database: str = Field(default_factory=lambda: os.getenv("PG_DB", "crypto_data"))
    user: str = Field(default_factory=lambda: os.getenv("PG_USER", "postgres"))
    password: str = Field(default_factory=lambda: os.getenv("PG_PASSWORD", ""))
    
    @property
    def connection_string(self) -> str:
        """Generate PostgreSQL connection string."""
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"
    
    @staticmethod
    def get_table_name(symbol: str, timeframe: str) -> str:
        """Generate table name from symbol and timeframe.
        
        Format: K{timeframe}{symbol} (e.g., K4hBTCUSDT)
        """
        tf = TIMEFRAME_MAP.get(timeframe, timeframe)
        return f"K{tf}{symbol.upper()}"
    
    @staticmethod
    def parse_table_name(table_name: str) -> Optional[tuple[str, str]]:
        """Parse table name to extract symbol and timeframe.
        
        Returns: (symbol, timeframe) or None if not a kline table
        """
        # Match pattern K{timeframe}{symbol}
        match = re.match(r'^K(\d+[mhdwM])(.+)$', table_name)
        if match:
            timeframe = match.group(1)
            symbol = match.group(2)
            return symbol, timeframe
        return None


class PostgresDatabase:
    """PostgreSQL database manager for historical OHLCV data.
    
    Provides efficient data retrieval from local PostgreSQL server,
    which is faster than fetching from remote APIs.
    
    Example:
        with PostgresDatabase() as db:
            df = db.get_ohlcv("BTCUSDT", "1h", start, end)
    """
    
    def __init__(self, config: Optional[PostgresConfig] = None):
        self.config = config or PostgresConfig()
        self._conn = None

    def connect(self) -> "PostgresDatabase":
        """Establish database connection."""
        try:
            import psycopg2
            self._conn = psycopg2.connect(
                host=self.config.host,
                port=self.config.port,
                database=self.config.database,
                user=self.config.user,
                password=self.config.password,
            )
        except ImportError:
            raise ImportError("psycopg2 not installed. Run: pip install psycopg2-binary")
        return self

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "PostgresDatabase":
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def conn(self):
        """Get active connection."""
        if not self._conn:
            raise RuntimeError("Database not connected. Call connect() first.")
        return self._conn

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> pl.DataFrame:
        """Retrieve OHLCV data as Polars DataFrame.
        
        Args:
            symbol: Trading pair symbol (e.g., "BTCUSDT")
            timeframe: Candle timeframe (e.g., "1h", "4h", "1d")
            start: Start timestamp (inclusive)
            end: End timestamp (inclusive)
            limit: Maximum number of rows
            
        Returns:
            Polars DataFrame with columns: timestamp, open, high, low, close, volume
        """
        # Build table name: K{timeframe}{symbol}
        table_name = PostgresConfig.get_table_name(symbol, timeframe)
        
        # Build query
        query = f"""
            SELECT 
                open_time as timestamp,
                open,
                high,
                low,
                close,
                volume,
                quote_volume,
                trade_count as trades
            FROM "{table_name}"
            WHERE 1=1
        """
        params = []

        if start:
            query += " AND open_time >= %s"
            params.append(start.timestamp() * 1000)  # Convert to milliseconds
        if end:
            query += " AND open_time <= %s"
            params.append(end.timestamp() * 1000)

        query += " ORDER BY open_time ASC"

        if limit:
            query += f" LIMIT {limit}"

        # Execute query and convert to Polars
        with self.conn.cursor() as cur:
            cur.execute(query, params)
            if cur.description is None:
                return pl.DataFrame()
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
        
        if not rows:
            # Return empty DataFrame with correct schema
            return pl.DataFrame({
                "timestamp": [],
                "open": [],
                "high": [],
                "low": [],
                "close": [],
                "volume": [],
                "quote_volume": [],
                "trades": [],
            })
        
        # Convert to Polars DataFrame
        df = pl.DataFrame(rows, schema=columns, orient="row")
        
        # Convert timestamp from milliseconds to Python datetime (UTC)
        # The timestamp column contains milliseconds since epoch as float
        # Binance timestamps are always UTC
        df = df.with_columns(
            pl.col("timestamp").cast(pl.Int64).cast(pl.Datetime("ms", time_zone="UTC")).alias("timestamp")
        )
        
        return df

    def get_symbols(self) -> list[str]:
        """Get list of all available symbols from kline tables."""
        query = """
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
              AND table_name LIKE 'K%'
        """
        with self.conn.cursor() as cur:
            cur.execute(query)
            tables = [row[0] for row in cur.fetchall()]
        
        # Extract unique symbols from table names
        symbols = set()
        for table in tables:
            parsed = PostgresConfig.parse_table_name(table)
            if parsed:
                symbols.add(parsed[0])
        
        return sorted(symbols)

    def get_timeframes(self, symbol: str) -> list[str]:
        """Get available timeframes for a symbol."""
        query = """
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
              AND table_name LIKE %s
        """
        pattern = f"K%{symbol.upper()}"
        
        with self.conn.cursor() as cur:
            cur.execute(query, [pattern])
            tables = [row[0] for row in cur.fetchall()]
        
        # Extract timeframes
        timeframes = []
        for table in tables:
            parsed = PostgresConfig.parse_table_name(table)
            if parsed and parsed[0] == symbol.upper():
                timeframes.append(parsed[1])
        
        return sorted(timeframes)

    def get_data_range(self, symbol: str, timeframe: str) -> Optional[tuple[datetime, datetime]]:
        """Get the time range of available data."""
        table_name = PostgresConfig.get_table_name(symbol, timeframe)
        
        query = f"""
            SELECT MIN(open_time), MAX(open_time)
            FROM "{table_name}"
        """
        try:
            with self.conn.cursor() as cur:
                cur.execute(query)
                result = cur.fetchone()
                if result and result[0]:
                    # Convert from milliseconds to UTC datetime
                    start = datetime.fromtimestamp(result[0] / 1000, tz=timezone.utc)
                    end = datetime.fromtimestamp(result[1] / 1000, tz=timezone.utc)
                    return start, end
        except Exception:
            pass
        return None

    def get_row_count(self, symbol: Optional[str] = None, timeframe: Optional[str] = None) -> int:
        """Get row count, optionally filtered."""
        if symbol and timeframe:
            # Query specific table
            table_name = PostgresConfig.get_table_name(symbol, timeframe)
            query = f'SELECT COUNT(*) FROM "{table_name}"'
            try:
                with self.conn.cursor() as cur:
                    cur.execute(query)
                    row = cur.fetchone()
                    return row[0] if row else 0
            except Exception:
                return 0
        else:
            # Sum all kline tables
            query = """
                SELECT table_name 
                FROM information_schema.tables 
                WHERE table_schema = 'public' 
                  AND table_name LIKE 'K%'
            """
            total = 0
            with self.conn.cursor() as cur:
                cur.execute(query)
                tables = [row[0] for row in cur.fetchall()]
                
                for table in tables[:50]:  # Limit to avoid slow query
                    parsed = PostgresConfig.parse_table_name(table)
                    if parsed:
                        try:
                            cur.execute(f'SELECT COUNT(*) FROM "{table}"')
                            row = cur.fetchone()
                            total += row[0] if row else 0
                        except Exception:
                            pass
            return total

    def table_exists(self, symbol: str, timeframe: str) -> bool:
        """Check if a specific table exists."""
        table_name = PostgresConfig.get_table_name(symbol, timeframe)
        query = """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables 
                WHERE table_schema = 'public' 
                  AND table_name = %s
            )
        """
        with self.conn.cursor() as cur:
            cur.execute(query, [table_name])
            row = cur.fetchone()
            return row[0] if row else False

    def check_connection(self) -> bool:
        """Test database connection."""
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT 1")
                return True
        except Exception:
            return False


# Convenience function
def get_postgres_db() -> PostgresDatabase:
    """Get a configured PostgreSQL database instance."""
    return PostgresDatabase()
