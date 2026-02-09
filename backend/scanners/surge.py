"""Surge Signal Scanner.

Scans for 1-hour sell volume surge signals relative to the previous day's average.
A surge signal indicates unusual selling pressure that may precede price moves.

Usage:
    duo scanner surge --date 2025-02-07 --threshold 10
    duo scanner surge --start-date 2025-02-01 --end-date 2025-02-07 --csv
"""

import csv
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from backend.core.time_utils import from_timestamp_ms, to_utc, utc_now
from backend.data.postgres import PostgresConfig, PostgresDatabase

# Configure logging
logger = logging.getLogger(__name__)


@dataclass
class SurgeSignal:
    """A detected surge signal."""
    
    symbol: str
    signal_date: datetime
    surge_ratio: float
    price: float
    yesterday_avg_sell_vol: float
    hourly_sell_vol: float
    status: str = "pending"
    note: str = ""
    
    @property
    def signal_time(self) -> str:
        """Return time portion as HH:MM:SS."""
        return self.signal_date.strftime("%H:%M:%S")
    
    @property
    def signal_date_str(self) -> str:
        """Return full datetime string."""
        return self.signal_date.strftime("%Y-%m-%d %H:%M:%S")
    
    def to_dict(self) -> dict:
        """Convert to dictionary for CSV export."""
        return {
            "symbol": self.symbol,
            "buy_surge_ratio": self.surge_ratio,  # Keep original name for compatibility
            "signal_time": self.signal_time,
            "signal_date": self.signal_date_str,
            "earliest_entry_time": "",
            "signal_price": self.price,
            "target_drop_pct": "",
            "target_price": "",
            "timeout_time": "",
            "status": self.status,
            "entry_time": "",
            "entry_price": "",
            "note": self.note,
        }


@dataclass
class ScanResult:
    """Result of a surge scan."""
    
    date: str
    signals: list[SurgeSignal] = field(default_factory=list)
    symbols_scanned: int = 0
    errors: int = 0
    
    def __len__(self) -> int:
        return len(self.signals)


class SurgeScanner:
    """Scanner for detecting sell volume surge signals.
    
    Detects when hourly sell volume exceeds a threshold multiple of
    the previous day's average hourly sell volume.
    
    Sell volume = Total volume - Taker buy volume (active_buy_volume)
    
    Example:
        scanner = SurgeScanner(threshold=10.0)
        signals = scanner.scan_date("2025-02-07")
    """
    
    def __init__(
        self,
        threshold: float = 10.0,
        max_multiple: float = 14008.0,
        console: Optional[Console] = None,
    ):
        """Initialize scanner.
        
        Args:
            threshold: Minimum surge ratio to trigger signal (default: 10x)
            max_multiple: Maximum surge ratio to filter outliers (default: 14008x)
            console: Rich console for output
        """
        self.threshold = threshold
        self.max_multiple = max_multiple
        self.console = console or Console()
        self._symbols_cache: Optional[list[str]] = None
    
    def get_all_usdt_symbols(self, db: PostgresDatabase) -> list[str]:
        """Retrieve all USDT trading pairs from PostgreSQL.
        
        Looks for tables with pattern K1d*USDT to find available pairs.
        """
        if self._symbols_cache is not None:
            return self._symbols_cache
        
        query = """
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' AND table_name LIKE 'K1d%'
        """
        
        with db.conn.cursor() as cur:
            cur.execute(query)
            tables = cur.fetchall()
        
        symbols = [
            row[0].replace("K1d", "")
            for row in tables
            if row[0].replace("K1d", "").endswith("USDT")
        ]
        
        self._symbols_cache = symbols
        logger.info(f"Found {len(symbols)} USDT pairs")
        return symbols
    
    def _date_to_ms_range(self, date_str: str) -> tuple[int, int]:
        """Convert date string to millisecond timestamp range (UTC).
        
        Args:
            date_str: Date in YYYY-MM-DD format
            
        Returns:
            (start_ms, end_ms) covering the full day
        """
        dt = to_utc(datetime.strptime(date_str, "%Y-%m-%d"))
        start_ms = int(dt.timestamp() * 1000)
        end_ms = start_ms + 86400 * 1000  # 24 hours
        return start_ms, end_ms
    
    def _ts_to_datetime(self, timestamp_ms: int) -> datetime:
        """Convert millisecond timestamp to UTC datetime."""
        return from_timestamp_ms(timestamp_ms)
    
    def scan_date(self, check_date: str, show_progress: bool = True) -> ScanResult:
        """Scan for surge signals on a specific date.
        
        Args:
            check_date: Date to scan (YYYY-MM-DD)
            show_progress: Show progress bar
            
        Returns:
            ScanResult with detected signals
        """
        result = ScanResult(date=check_date)
        
        # Calculate yesterday's date
        check_dt = to_utc(datetime.strptime(check_date, "%Y-%m-%d"))
        yesterday = (check_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        
        y_start_ms, y_end_ms = self._date_to_ms_range(yesterday)
        c_start_ms, c_end_ms = self._date_to_ms_range(check_date)
        
        with PostgresDatabase() as db:
            symbols = self.get_all_usdt_symbols(db)
            result.symbols_scanned = len(symbols)
            
            if show_progress:
                progress = Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    console=self.console,
                )
                task = progress.add_task(f"Scanning {check_date}...", total=None)
                progress.start()
            
            try:
                for symbol in symbols:
                    try:
                        signal = self._scan_symbol(
                            db, symbol, 
                            y_start_ms, y_end_ms,
                            c_start_ms, c_end_ms
                        )
                        if signal:
                            result.signals.append(signal)
                    except Exception as e:
                        logger.debug(f"Error scanning {symbol}: {e}")
                        result.errors += 1
                        continue
            finally:
                if show_progress:
                    progress.stop()
        
        return result
    
    def _scan_symbol(
        self,
        db: PostgresDatabase,
        symbol: str,
        y_start_ms: int,
        y_end_ms: int,
        c_start_ms: int,
        c_end_ms: int,
    ) -> Optional[SurgeSignal]:
        """Scan a single symbol for surge signal.
        
        Args:
            db: Database connection
            symbol: Trading pair symbol
            y_start_ms: Yesterday start timestamp (ms)
            y_end_ms: Yesterday end timestamp (ms)
            c_start_ms: Check date start timestamp (ms)
            c_end_ms: Check date end timestamp (ms)
            
        Returns:
            SurgeSignal if detected, None otherwise
        """
        # 1. Get yesterday's daily data to calculate average hourly sell volume
        daily_table = PostgresConfig.get_table_name(symbol, "1d")
        
        query_daily = f'''
            SELECT volume, active_buy_volume
            FROM "{daily_table}"
            WHERE open_time >= %s AND open_time < %s
        '''
        
        with db.conn.cursor() as cur:
            cur.execute(query_daily, (y_start_ms, y_end_ms))
            y_row = cur.fetchone()
        
        if not y_row or y_row[0] is None or y_row[1] is None:
            return None
        
        y_total_vol, y_buy_vol = float(y_row[0]), float(y_row[1])
        y_sell_vol = y_total_vol - y_buy_vol
        y_avg_hour_sell = y_sell_vol / 24.0
        
        if y_avg_hour_sell <= 0:
            return None
        
        # 2. Get today's hourly klines
        hourly_table = PostgresConfig.get_table_name(symbol, "1h")
        
        query_hourly = f'''
            SELECT open_time, volume, active_buy_volume, close
            FROM "{hourly_table}"
            WHERE open_time >= %s AND open_time < %s
            ORDER BY open_time ASC
        '''
        
        with db.conn.cursor() as cur:
            cur.execute(query_hourly, (c_start_ms, c_end_ms))
            hourly_rows = cur.fetchall()
        
        if not hourly_rows:
            return None
        
        # 3. Find first hour with surge
        for row in hourly_rows:
            ts, vol, buy_vol, price = row
            if vol is None or buy_vol is None or price is None:
                continue
            
            vol, buy_vol, price = float(vol), float(buy_vol), float(price)
            sell_vol = vol - buy_vol
            ratio = sell_vol / y_avg_hour_sell
            
            if self.threshold <= ratio <= self.max_multiple:
                return SurgeSignal(
                    symbol=symbol,
                    signal_date=self._ts_to_datetime(ts),
                    surge_ratio=ratio,
                    price=price,
                    yesterday_avg_sell_vol=y_avg_hour_sell,
                    hourly_sell_vol=sell_vol,
                )
        
        return None
    
    def scan_date_range(
        self,
        start_date: str,
        end_date: str,
        show_progress: bool = True,
    ) -> list[ScanResult]:
        """Scan for signals over a date range.
        
        Args:
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
            show_progress: Show progress
            
        Returns:
            List of ScanResult, one per date
        """
        results = []
        
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        
        current = start_dt
        while current <= end_dt:
            date_str = current.strftime("%Y-%m-%d")
            result = self.scan_date(date_str, show_progress=show_progress)
            results.append(result)
            
            if result.signals:
                self.console.print(f"[green]✓[/green] {date_str}: {len(result.signals)} signals")
            else:
                self.console.print(f"[dim]○ {date_str}: no signals[/dim]")
            
            current += timedelta(days=1)
        
        return results
    
    def print_signals(self, signals: list[SurgeSignal], max_rows: int = 30) -> None:
        """Print signals in a formatted table.
        
        Args:
            signals: List of signals to display
            max_rows: Maximum rows to display
        """
        if not signals:
            self.console.print("[yellow]No signals found.[/yellow]")
            return
        
        table = Table(title=f"🔥 Surge Signals ({len(signals)} total)")
        table.add_column("Symbol", style="cyan")
        table.add_column("Time", style="dim")
        table.add_column("Ratio", justify="right", style="yellow")
        table.add_column("Price", justify="right")
        
        for signal in signals[:max_rows]:
            ratio_color = "red" if signal.surge_ratio >= 20 else "yellow"
            table.add_row(
                signal.symbol,
                signal.signal_date_str,
                f"[{ratio_color}]{signal.surge_ratio:.2f}x[/{ratio_color}]",
                f"{signal.price:.6f}",
            )
        
        self.console.print(table)
        
        if len(signals) > max_rows:
            self.console.print(f"[dim]... and {len(signals) - max_rows} more[/dim]")
    
    def export_csv(
        self,
        signals: list[SurgeSignal],
        filename: Optional[str] = None,
    ) -> Path:
        """Export signals to CSV file.
        
        Args:
            signals: Signals to export
            filename: Output filename (auto-generated if None)
            
        Returns:
            Path to created file
        """
        if not filename:
            timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
            # Default to PROJECT_ROOT/reports/
            reports_dir = Path(__file__).resolve().parent.parent.parent / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            filename = str(reports_dir / f"surge_signals_{timestamp}.csv")
        
        filepath = Path(filename)
        
        fieldnames = [
            "symbol", "buy_surge_ratio", "signal_time", "signal_date",
            "earliest_entry_time", "signal_price", "target_drop_pct",
            "target_price", "timeout_time", "status", "entry_time",
            "entry_price", "note",
        ]
        
        with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for signal in signals:
                writer.writerow(signal.to_dict())
        
        self.console.print(f"[green]📄 Exported to {filepath}[/green]")
        return filepath
