"""Backtest engine - core simulation logic.

The engine processes historical data candle-by-candle, executing strategy
signals and tracking portfolio state.
"""

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional

import polars as pl
from dotenv import load_dotenv
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn

from backend.core.models import (
    OHLCV, 
    Timeframe, 
    Signal, 
    SignalType, 
    Position, 
    PositionSide,
    Portfolio,
    Trade,
)
from backend.core.time_utils import format_date
from backend.backtest.config import BacktestConfig
from backend.backtest.metrics import BacktestMetrics, calculate_metrics
from backend.strategies.base import BaseStrategy

# Load environment variables
load_dotenv()


class DataSource(str, Enum):
    """Data source for backtest."""
    DUCKDB = "duckdb"      # Local DuckDB (default)
    POSTGRES = "postgres"  # Local PostgreSQL server
    AUTO = "auto"          # Auto-detect: prefer PostgreSQL if available


class BacktestEngine:
    """Event-driven backtest engine.
    
    Processes historical candles through a strategy and simulates
    order execution with realistic costs.
    
    Example:
        engine = BacktestEngine(config)
        strategy = SMACrossStrategy(fast=10, slow=30)
        metrics = engine.run(strategy)
        print(metrics.summary())
        
        # Use PostgreSQL for faster data loading
        engine = BacktestEngine(config, data_source=DataSource.POSTGRES)
        metrics = engine.run(strategy)
    """
    
    def __init__(
        self, 
        config: BacktestConfig, 
        verbose: bool = True,
        data_source: DataSource = DataSource.AUTO,
    ):
        """Initialize backtest engine.
        
        Args:
            config: Backtest configuration
            verbose: Show progress output
            data_source: Where to load historical data from
        """
        self.config = config
        self.verbose = verbose
        self.data_source = data_source
        self.console = Console()
        
        # State
        self._portfolio: Portfolio | None = None
        self._equity_curve: list[tuple[datetime, Decimal]] = []
        self._signals: list[Signal] = []
        self._actual_data_source: str | None = None
        
        # Position management tracking
        self._entries_today: int = 0
        self._current_date: datetime | None = None

    def _get_portfolio(self) -> Portfolio:
        """Get portfolio (raises if not initialized)."""
        if self._portfolio is None:
            raise RuntimeError("Portfolio not initialized. Call run() first.")
        return self._portfolio

    def run(self, strategy: BaseStrategy, data: pl.DataFrame | None = None) -> BacktestMetrics:
        """Run backtest with the given strategy.
        
        Args:
            strategy: Trading strategy instance
            data: Optional DataFrame with OHLCV data. If not provided,
                  data will be loaded from the database.
                  
        Returns:
            BacktestMetrics with comprehensive performance analysis
        """
        # Reset state
        strategy.reset()
        self._equity_curve = []
        self._signals = []
        
        # Initialize portfolio
        self._portfolio = Portfolio(
            initial_capital=self.config.initial_capital,
            cash=self.config.initial_capital,
            commission_rate=self.config.commission_rate,
        )
        
        # Load data if not provided
        if data is None:
            data = self._load_data()
        
        if data.is_empty():
            raise ValueError(f"No data available for {self.config.symbol} {self.config.timeframe.value}")
        
        # Get time range
        timestamps = data["timestamp"].to_list()
        start_date = timestamps[0]
        end_date = timestamps[-1]
        
        if self.verbose:
            self.console.print(f"\n[bold]Running backtest: {strategy.name}[/bold]")
            self.console.print(f"  Symbol: [cyan]{self.config.symbol}[/cyan]")
            self.console.print(f"  Period: {format_date(start_date)} → {format_date(end_date)} UTC")
            self.console.print(f"  Candles: {len(data):,}")
            if self._actual_data_source:
                self.console.print(f"  Data source: [dim]{self._actual_data_source}[/dim]")
            self.console.print()
        
        # Run simulation
        self._run_simulation(strategy, data)
        
        # Calculate metrics
        metrics = calculate_metrics(
            portfolio=self._portfolio,
            equity_curve=self._equity_curve,
            config_symbol=self.config.symbol,
            config_timeframe=self.config.timeframe.value,
            start_date=start_date,
            end_date=end_date,
        )
        
        return metrics

    def _load_data(self) -> pl.DataFrame:
        """Load historical data from configured data source.
        
        Tries PostgreSQL first (if configured), falls back to DuckDB.
        """
        source = self.data_source
        
        # Auto-detect: try PostgreSQL first
        if source == DataSource.AUTO:
            if os.getenv("PG_HOST"):
                source = DataSource.POSTGRES
            else:
                source = DataSource.DUCKDB
        
        # Try PostgreSQL
        if source == DataSource.POSTGRES:
            try:
                df = self._load_from_postgres()
                if not df.is_empty():
                    self._actual_data_source = "PostgreSQL"
                    return df
            except Exception as e:
                if self.verbose:
                    self.console.print(f"[yellow]PostgreSQL unavailable: {e}[/yellow]")
                    self.console.print("[dim]Falling back to DuckDB...[/dim]")
        
        # Fall back to DuckDB
        df = self._load_from_duckdb()
        self._actual_data_source = "DuckDB"
        return df

    def _load_from_postgres(self) -> pl.DataFrame:
        """Load data from PostgreSQL."""
        from backend.data.postgres import PostgresDatabase
        
        with PostgresDatabase() as db:
            df = db.get_ohlcv(
                symbol=self.config.symbol,
                timeframe=self.config.timeframe.value,
                start=self.config.start_date,
                end=self.config.end_date,
            )
        return df

    def _load_from_duckdb(self) -> pl.DataFrame:
        """Load data from DuckDB."""
        from backend.data.database import Database
        
        with Database() as db:
            df = db.get_ohlcv(
                symbol=self.config.symbol,
                timeframe=self.config.timeframe,
                start=self.config.start_date,
                end=self.config.end_date,
            )
        return df

    def _run_simulation(self, strategy: BaseStrategy, data: pl.DataFrame) -> None:
        """Execute the main simulation loop."""
        
        # Convert to list of candles for iteration
        rows = data.iter_rows(named=True)
        total_rows = len(data)
        
        progress_context = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
            disable=not self.verbose,
        )
        
        with progress_context as progress:
            task = progress.add_task("Processing candles...", total=total_rows)
            
            for row in rows:
                candle = self._row_to_ohlcv(row)
                
                # Update equity curve
                current_equity = self._calculate_equity(candle.close)
                self._equity_curve.append((candle.timestamp, current_equity))
                
                # Check stop loss / take profit
                self._check_exit_conditions(candle)
                
                # Check max drawdown
                if self._check_max_drawdown():
                    if self.verbose:
                        self.console.print("[red]Max drawdown reached, stopping backtest[/red]")
                    break
                
                # Get strategy signal
                signal = strategy.on_candle(candle)
                
                if signal:
                    self._signals.append(signal)
                    self._process_signal(signal, candle, strategy)
                
                progress.advance(task)
        
        # Close any remaining position at end
        if self._portfolio and self._portfolio.positions:
            last_row = data.tail(1).iter_rows(named=True)
            for row in last_row:
                last_candle = self._row_to_ohlcv(row)
                for symbol in list(self._portfolio.positions.keys()):
                    self._close_position(symbol, last_candle.close, last_candle.timestamp)

    def _row_to_ohlcv(self, row: dict) -> OHLCV:
        """Convert a DataFrame row to OHLCV model."""
        return OHLCV(
            symbol=self.config.symbol,
            timeframe=self.config.timeframe,
            timestamp=row["timestamp"],
            open=Decimal(str(row["open"])),
            high=Decimal(str(row["high"])),
            low=Decimal(str(row["low"])),
            close=Decimal(str(row["close"])),
            volume=Decimal(str(row["volume"])),
            quote_volume=Decimal(str(row["quote_volume"])) if row.get("quote_volume") else None,
            trades=row.get("trades"),
        )

    def _calculate_equity(self, current_price: Decimal) -> Decimal:
        """Calculate current portfolio equity."""
        equity = self._get_portfolio().cash
        
        for symbol, position in self._get_portfolio().positions.items():
            # Add position value + unrealized PnL
            margin = position.margin_required()
            unrealized_pnl = position.unrealized_pnl(current_price)
            equity += margin + unrealized_pnl
        
        return equity

    def _process_signal(self, signal: Signal, candle: OHLCV, strategy: BaseStrategy) -> None:
        """Process a trading signal."""
        symbol = signal.symbol
        has_position = symbol in self._get_portfolio().positions
        
        # Determine execution price (with slippage)
        exec_price = self._get_execution_price(signal, candle)
        
        if signal.signal_type == SignalType.LONG:
            if not has_position:
                self._open_position(PositionSide.LONG, exec_price, candle.timestamp, strategy)
                
        elif signal.signal_type == SignalType.SHORT:
            if not has_position:
                self._open_position(PositionSide.SHORT, exec_price, candle.timestamp, strategy)
                
        elif signal.signal_type == SignalType.CLOSE_LONG:
            if has_position and self._get_portfolio().positions[symbol].side == PositionSide.LONG:
                self._close_position(symbol, exec_price, candle.timestamp)
                strategy.set_position(False)
                
        elif signal.signal_type == SignalType.CLOSE_SHORT:
            if has_position and self._get_portfolio().positions[symbol].side == PositionSide.SHORT:
                self._close_position(symbol, exec_price, candle.timestamp)
                strategy.set_position(False)
                
        elif signal.signal_type == SignalType.FLAT:
            if has_position:
                self._close_position(symbol, exec_price, candle.timestamp)
                strategy.set_position(False)

    def _get_execution_price(self, signal: Signal, candle: OHLCV) -> Decimal:
        """Calculate execution price with slippage."""
        base_price = signal.price
        slippage = base_price * self.config.slippage_rate
        
        # Slippage works against us
        if signal.signal_type in (SignalType.LONG, SignalType.CLOSE_SHORT):
            return base_price + slippage  # Pay more to buy
        else:
            return base_price - slippage  # Receive less to sell

    def _open_position(
        self, 
        side: PositionSide, 
        price: Decimal, 
        timestamp: datetime,
        strategy: BaseStrategy,
    ) -> None:
        """Open a new position."""
        symbol = self.config.symbol
        
        # Check max concurrent positions limit
        current_positions = len(self._get_portfolio().positions)
        if current_positions >= self.config.max_positions:
            if self.verbose:
                self.console.print(
                    f"[yellow]Max positions reached ({self.config.max_positions}), skipping entry[/yellow]"
                )
            return
        
        # Check daily entry limit
        if self.config.max_entries_per_day is not None:
            # Reset counter on new day
            candle_date = timestamp.date()
            if self._current_date is None or candle_date != self._current_date:
                self._current_date = candle_date
                self._entries_today = 0
            
            if self._entries_today >= self.config.max_entries_per_day:
                if self.verbose:
                    self.console.print(
                        f"[yellow]Max daily entries reached ({self.config.max_entries_per_day}), skipping[/yellow]"
                    )
                return
        
        # Calculate position size
        available_capital = self._get_portfolio().cash * self.config.position_size_pct
        margin_per_unit = price / self.config.leverage
        size = available_capital / margin_per_unit
        
        # Calculate stop loss / take profit prices
        stop_loss = None
        take_profit = None
        
        if self.config.stop_loss_pct:
            if side == PositionSide.LONG:
                stop_loss = price * (1 - self.config.stop_loss_pct)
            else:
                stop_loss = price * (1 + self.config.stop_loss_pct)
        
        if self.config.take_profit_pct:
            if side == PositionSide.LONG:
                take_profit = price * (1 + self.config.take_profit_pct)
            else:
                take_profit = price * (1 - self.config.take_profit_pct)
        
        try:
            self._portfolio = self._get_portfolio().open_position(
                symbol=symbol,
                side=side,
                size=size,
                price=price,
                timestamp=timestamp,
                leverage=self.config.leverage,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )
            strategy.set_position(True, price, timestamp)
            
            # Track daily entries
            self._entries_today += 1
            
        except ValueError as e:
            if self.verbose:
                self.console.print(f"[yellow]Could not open position: {e}[/yellow]")

    def _close_position(self, symbol: str, price: Decimal, timestamp: datetime) -> None:
        """Close an existing position."""
        trade_id = str(uuid.uuid4())[:8]
        
        try:
            self._portfolio = self._get_portfolio().close_position(
                symbol=symbol,
                price=price,
                timestamp=timestamp,
                trade_id=trade_id,
            )
        except ValueError as e:
            if self.verbose:
                self.console.print(f"[yellow]Could not close position: {e}[/yellow]")

    def _check_exit_conditions(self, candle: OHLCV) -> None:
        """Check and execute stop loss / take profit."""
        symbol = self.config.symbol
        
        if symbol not in self._get_portfolio().positions:
            return
        
        position = self._get_portfolio().positions[symbol]
        
        # Check stop loss
        if position.stop_loss:
            if position.side == PositionSide.LONG and candle.low <= position.stop_loss:
                self._close_position(symbol, position.stop_loss, candle.timestamp)
                return
            elif position.side == PositionSide.SHORT and candle.high >= position.stop_loss:
                self._close_position(symbol, position.stop_loss, candle.timestamp)
                return
        
        # Check take profit
        if position.take_profit:
            if position.side == PositionSide.LONG and candle.high >= position.take_profit:
                self._close_position(symbol, position.take_profit, candle.timestamp)
                return
            elif position.side == PositionSide.SHORT and candle.low <= position.take_profit:
                self._close_position(symbol, position.take_profit, candle.timestamp)
                return

    def _check_max_drawdown(self) -> bool:
        """Check if max drawdown limit is breached."""
        if not self.config.max_drawdown_pct or len(self._equity_curve) < 2:
            return False
        
        peak = max(eq for _, eq in self._equity_curve)
        current = self._equity_curve[-1][1]
        
        if peak > 0:
            drawdown = (peak - current) / peak
            if drawdown >= self.config.max_drawdown_pct:
                return True
        
        return False

    @property
    def portfolio(self) -> Optional[Portfolio]:
        """Get current portfolio state."""
        return self._portfolio

    @property
    def equity_curve(self) -> list[tuple[datetime, Decimal]]:
        """Get equity curve data."""
        return self._equity_curve

    @property
    def signals(self) -> list[Signal]:
        """Get all signals generated during backtest."""
        return self._signals
