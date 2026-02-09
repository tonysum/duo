"""Data management CLI commands.

Commands for fetching, listing, and managing market data.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.table import Table

from backend.core.models import Timeframe
from backend.core.time_utils import utc_now, format_date, parse_date, to_timestamp_ms
from backend.data.database import Database, DatabaseConfig

app = typer.Typer(no_args_is_help=True)
console = Console()


def parse_timeframe(value: str) -> Timeframe:
    """Parse timeframe string to enum."""
    try:
        return Timeframe(value)
    except ValueError:
        valid = ", ".join(t.value for t in Timeframe)
        raise typer.BadParameter(f"Invalid timeframe '{value}'. Valid: {valid}")


@app.command("fetch")
def fetch_data(
    symbol: str = typer.Argument(..., help="Trading pair symbol (e.g., BTCUSDT)"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Candlestick timeframe"),
    start: Optional[str] = typer.Option(None, "-s", "--start", help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "-e", "--end", help="End date (YYYY-MM-DD)"),
    days: int = typer.Option(30, "-d", "--days", help="Number of days to fetch (if no start/end)"),
):
    """
    📥 Fetch historical market data from Binance.
    
    Examples:
        duo data fetch BTCUSDT --timeframe 1h --days 90
        duo data fetch ETHUSDT -t 15m -s 2024-01-01 -e 2024-06-01
    """
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    # Parse dates (all in UTC)
    if start:
        start_dt = parse_date(start)
    else:
        start_dt = utc_now() - timedelta(days=days)
    
    if end:
        end_dt = parse_date(end)
    else:
        end_dt = utc_now()
    
    console.print(f"\n[bold]Fetching data for [cyan]{symbol}[/cyan] ({tf.value})[/bold]")
    console.print(f"  📅 Range: {format_date(start_dt)} → {format_date(end_dt)} UTC")
    
    async def _fetch():
        from backend.models.client import BinanceFuturesClient
        
        async with BinanceFuturesClient() as client:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("Fetching candles...", total=None)
                
                candles = await client.get_klines(
                    symbol=symbol,
                    interval=tf.value,
                    start_time=to_timestamp_ms(start_dt),
                    end_time=to_timestamp_ms(end_dt),
                    limit=1500,
                )
                
                progress.update(task, completed=100, total=100)
        
        return candles
    
    try:
        candles = asyncio.run(_fetch())
        console.print(f"  ✅ Fetched [green]{len(candles)}[/green] candles")
        
        # Store in database
        from backend.core.models import OHLCV
        from decimal import Decimal
        
        with Database() as db:
            ohlcv_list = [
                OHLCV(
                    symbol=symbol,
                    timeframe=tf,
                    timestamp=datetime.fromtimestamp(c.open_time / 1000),
                    open=Decimal(str(c.open)),
                    high=Decimal(str(c.high)),
                    low=Decimal(str(c.low)),
                    close=Decimal(str(c.close)),
                    volume=Decimal(str(c.volume)),
                    quote_volume=Decimal(str(c.quote_asset_volume)),
                    trades=c.number_of_trades,
                )
                for c in candles
            ]
            inserted = db.insert_ohlcv(ohlcv_list)
            console.print(f"  💾 Stored [green]{inserted}[/green] candles to database")
        
    except Exception as e:
        console.print(f"  [red]❌ Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("list")
def list_data(
    symbol: Optional[str] = typer.Option(None, "-s", "--symbol", help="Filter by symbol"),
):
    """
    📋 List available market data in the database.
    """
    try:
        with Database() as db:
            symbols = db.get_symbols()
            
            if not symbols:
                console.print("[yellow]No data found in database.[/yellow]")
                console.print("Use [cyan]duo data fetch[/cyan] to download data.")
                return
            
            if symbol:
                symbols = [s for s in symbols if symbol.upper() in s]
            
            table = Table(title="📊 Available Market Data")
            table.add_column("Symbol", style="cyan")
            table.add_column("Timeframe", style="green")
            table.add_column("Start", style="dim")
            table.add_column("End", style="dim")
            table.add_column("Rows", justify="right", style="yellow")
            
            for sym in symbols:
                timeframes = db.get_timeframes(sym)
                for tf in timeframes:
                    range_data = db.get_data_range(sym, tf)
                    row_count = db.get_row_count(sym, tf)
                    
                    if range_data:
                        start_str = format_date(range_data[0])
                        end_str = format_date(range_data[1])
                    else:
                        start_str = end_str = "-"
                    
                    table.add_row(sym, tf.value, start_str, end_str, f"{row_count:,}")
            
            console.print(table)
            
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("export")
def export_data(
    symbol: str = typer.Argument(..., help="Symbol to export"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Timeframe to export"),
    output: Path = typer.Option(Path("export.parquet"), "-o", "--output", help="Output file path"),
):
    """
    📤 Export data to Parquet file.
    """
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    try:
        with Database() as db:
            db.export_parquet(output, symbol, tf)
            console.print(f"✅ Exported to [cyan]{output}[/cyan]")
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("info")
def data_info(
    symbol: str = typer.Argument(..., help="Symbol to show info for"),
):
    """
    ℹ️  Show detailed information about stored data.
    """
    symbol = symbol.upper()
    
    try:
        with Database() as db:
            timeframes = db.get_timeframes(symbol)
            
            if not timeframes:
                console.print(f"[yellow]No data found for {symbol}[/yellow]")
                return
            
            console.print(f"\n[bold]Data Summary for [cyan]{symbol}[/cyan][/bold]\n")
            
            for tf in timeframes:
                range_data = db.get_data_range(symbol, tf)
                row_count = db.get_row_count(symbol, tf)
                
                if range_data:
                    days = (range_data[1] - range_data[0]).days
                    console.print(f"  [green]{tf.value:>4}[/green]: {row_count:>8,} candles | "
                                f"{format_date(range_data[0])} → {format_date(range_data[1])} UTC "
                                f"({days} days)")
                    
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("status")
def data_status():
    """
    🔍 Check status of all data sources (DuckDB & PostgreSQL).
    """
    from backend.data.postgres import PostgresDatabase, PostgresConfig
    
    console.print("\n[bold]📊 Data Sources Status[/bold]\n")
    
    # Check DuckDB
    console.print("[bold cyan]DuckDB (Local)[/bold cyan]")
    try:
        with Database() as db:
            symbols = db.get_symbols()
            if symbols:
                total_rows = sum(
                    db.get_row_count(s, tf) 
                    for s in symbols 
                    for tf in db.get_timeframes(s)
                )
                console.print(f"  ✅ Connected")
                console.print(f"  📁 Symbols: {len(symbols)}")
                console.print(f"  📈 Total rows: {total_rows:,}")
            else:
                console.print(f"  ✅ Connected (empty)")
    except Exception as e:
        console.print(f"  ❌ Error: {e}")
    
    # Check PostgreSQL
    console.print("\n[bold cyan]PostgreSQL (Remote)[/bold cyan]")
    config = PostgresConfig()
    console.print(f"  🔗 Host: {config.host}:{config.port}")
    console.print(f"  🗄️  Database: {config.database}")
    
    try:
        with PostgresDatabase() as pg_db:
            if pg_db.check_connection():
                symbols = pg_db.get_symbols()
                console.print(f"  ✅ Connected")
                console.print(f"  📁 Symbols: {len(symbols)}")
                if symbols:
                    total = pg_db.get_row_count()
                    console.print(f"  📈 Total rows: {total:,}")
            else:
                console.print(f"  ❌ Connection test failed")
    except Exception as e:
        console.print(f"  ❌ Cannot connect: {e}")
        console.print(f"  💡 Check PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD in .env")


@app.command("pg-list")
def pg_list_data(
    symbol: Optional[str] = typer.Option(None, "-s", "--symbol", help="Filter by symbol"),
):
    """
    📋 List available market data in PostgreSQL.
    """
    from backend.data.postgres import PostgresDatabase
    
    try:
        with PostgresDatabase() as db:
            symbols = db.get_symbols()
            
            if not symbols:
                console.print("[yellow]No data found in PostgreSQL.[/yellow]")
                return
            
            if symbol:
                symbols = [s for s in symbols if symbol.upper() in s.upper()]
            
            table = Table(title="📊 PostgreSQL Market Data")
            table.add_column("Symbol", style="cyan")
            table.add_column("Timeframe", style="green")
            table.add_column("Start", style="dim")
            table.add_column("End", style="dim")
            table.add_column("Rows", justify="right", style="yellow")
            
            for sym in symbols:
                timeframes = db.get_timeframes(sym)
                for tf in timeframes:
                    range_data = db.get_data_range(sym, tf)
                    row_count = db.get_row_count(sym, tf)
                    
                    if range_data:
                        start_str = format_date(range_data[0])
                        end_str = format_date(range_data[1])
                    else:
                        start_str = end_str = "-"
                    
                    table.add_row(sym, tf, start_str, end_str, f"{row_count:,}")
            
            console.print(table)
            
    except Exception as e:
        console.print(f"[red]❌ Error connecting to PostgreSQL: {e}[/red]")
        console.print("[dim]Check your .env file for PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD[/dim]")
        raise typer.Exit(1)


@app.command("pg-info")
def pg_data_info(
    symbol: str = typer.Argument(..., help="Symbol to show info for"),
):
    """
    ℹ️  Show detailed PostgreSQL data information for a symbol.
    """
    from backend.data.postgres import PostgresDatabase
    
    symbol = symbol.upper()
    
    try:
        with PostgresDatabase() as db:
            timeframes = db.get_timeframes(symbol)
            
            if not timeframes:
                console.print(f"[yellow]No data found for {symbol} in PostgreSQL[/yellow]")
                return
            
            console.print(f"\n[bold]PostgreSQL Data for [cyan]{symbol}[/cyan][/bold]\n")
            
            for tf in timeframes:
                range_data = db.get_data_range(symbol, tf)
                row_count = db.get_row_count(symbol, tf)
                
                if range_data:
                    days = (range_data[1] - range_data[0]).days
                    console.print(f"  [green]{tf:>4}[/green]: {row_count:>8,} candles | "
                                f"{format_date(range_data[0])} → {format_date(range_data[1])} UTC "
                                f"({days} days)")
                    
    except Exception as e:
        console.print(f"[red]❌ Error: {e}[/red]")
        raise typer.Exit(1)
