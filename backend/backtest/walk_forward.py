"""Walk-Forward Analysis for strategy validation.

Walk-forward analysis divides historical data into multiple in-sample (training)
and out-of-sample (testing) periods, optimizing on each training period and
validating on the subsequent test period.

This helps detect overfitting and provides more realistic performance estimates.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any, Optional, Type
import math

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn
from rich.table import Table
from rich.panel import Panel

from backend.core.params import ParameterRange
from backend.core.time_utils import format_date
from backend.backtest.config import BacktestConfig
from backend.backtest.engine import BacktestEngine, DataSource
from backend.backtest.metrics import BacktestMetrics
from backend.backtest.optimizer import GridSearchOptimizer, OptimizationMetric
from backend.strategies.base import BaseStrategy


class WalkForwardMethod(str, Enum):
    """Walk-forward window methods."""
    ANCHORED = "anchored"    # Training window grows (anchored at start)
    ROLLING = "rolling"      # Fixed-size rolling window


@dataclass
class WalkForwardWindow:
    """A single walk-forward window."""
    window_id: int
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime
    
    # Results
    best_params: Optional[dict[str, Any]] = None
    train_metrics: Optional[BacktestMetrics] = None
    test_metrics: Optional[BacktestMetrics] = None
    optimization_score: float = 0.0
    
    @property
    def train_days(self) -> int:
        return (self.train_end - self.train_start).days
    
    @property
    def test_days(self) -> int:
        return (self.test_end - self.test_start).days


@dataclass
class WalkForwardResult:
    """Complete walk-forward analysis results."""
    strategy_name: str
    symbol: str
    timeframe: str
    method: WalkForwardMethod
    optimization_metric: OptimizationMetric
    
    # Configuration
    train_period_days: int
    test_period_days: int
    total_windows: int
    
    # Results
    windows: list[WalkForwardWindow] = field(default_factory=list)
    
    # Aggregated metrics
    @property
    def completed_windows(self) -> int:
        return len([w for w in self.windows if w.test_metrics is not None])
    
    @property
    def total_test_return(self) -> Decimal:
        """Compound return across all test periods."""
        compound = Decimal("1.0")
        for w in self.windows:
            if w.test_metrics:
                compound *= (1 + w.test_metrics.total_return / 100)
        return (compound - 1) * 100
    
    @property
    def avg_test_return(self) -> float:
        """Average return per test window."""
        returns = [float(w.test_metrics.total_return) for w in self.windows if w.test_metrics]
        return sum(returns) / len(returns) if returns else 0.0
    
    @property
    def avg_train_return(self) -> float:
        """Average return per training window."""
        returns = [float(w.train_metrics.total_return) for w in self.windows if w.train_metrics]
        return sum(returns) / len(returns) if returns else 0.0
    
    @property
    def win_rate(self) -> float:
        """Percentage of profitable test windows."""
        profitable = sum(1 for w in self.windows if w.test_metrics and w.test_metrics.total_return > 0)
        return (profitable / self.completed_windows * 100) if self.completed_windows > 0 else 0.0
    
    @property
    def robustness_ratio(self) -> float:
        """Ratio of avg test return to avg train return.
        
        Values close to 1.0 indicate good robustness (no overfitting).
        Values much less than 1.0 suggest overfitting.
        """
        if self.avg_train_return == 0:
            return 0.0
        return self.avg_test_return / self.avg_train_return
    
    @property
    def avg_test_sharpe(self) -> float:
        """Average Sharpe ratio across test periods."""
        sharpes = [w.test_metrics.sharpe_ratio for w in self.windows if w.test_metrics]
        return sum(sharpes) / len(sharpes) if sharpes else 0.0
    
    @property
    def avg_test_max_dd(self) -> float:
        """Average max drawdown across test periods."""
        dds = [float(w.test_metrics.max_drawdown) for w in self.windows if w.test_metrics]
        return sum(dds) / len(dds) if dds else 0.0
    
    def print_summary(self, console: Optional[Console] = None) -> None:
        """Print walk-forward analysis summary."""
        console = console or Console()
        
        console.print(f"\n[bold]📊 Walk-Forward Analysis Results[/bold]")
        console.print(f"  Strategy: [cyan]{self.strategy_name}[/cyan]")
        console.print(f"  Symbol: {self.symbol} | Timeframe: {self.timeframe}")
        console.print(f"  Method: {self.method.value}")
        console.print(f"  Train: {self.train_period_days} days | Test: {self.test_period_days} days")
        console.print(f"  Windows: {self.completed_windows}/{self.total_windows}")
        
        # Performance summary
        console.print(f"\n[bold]Performance Summary:[/bold]")
        
        ret_color = "green" if self.total_test_return > 0 else "red"
        console.print(f"  Total Test Return: [{ret_color}]{self.total_test_return:+.2f}%[/{ret_color}]")
        console.print(f"  Avg Test Return: {self.avg_test_return:+.2f}%")
        console.print(f"  Avg Train Return: {self.avg_train_return:+.2f}%")
        console.print(f"  Test Win Rate: {self.win_rate:.1f}%")
        console.print(f"  Avg Test Sharpe: {self.avg_test_sharpe:.2f}")
        console.print(f"  Avg Test Max DD: {self.avg_test_max_dd:.2f}%")
        
        # Robustness
        ratio = self.robustness_ratio
        if ratio >= 0.8:
            rob_color = "green"
            rob_label = "Good"
        elif ratio >= 0.5:
            rob_color = "yellow"
            rob_label = "Fair"
        else:
            rob_color = "red"
            rob_label = "Poor (possible overfitting)"
        
        console.print(f"\n[bold]Robustness:[/bold]")
        console.print(f"  Ratio (Test/Train): [{rob_color}]{ratio:.2f} ({rob_label})[/{rob_color}]")
        
        # Window details table
        console.print(f"\n[bold]Window Details:[/bold]")
        table = Table()
        table.add_column("#", justify="right", style="dim")
        table.add_column("Train Period", style="dim")
        table.add_column("Test Period", style="dim")
        table.add_column("Params", style="cyan")
        table.add_column("Train Ret", justify="right")
        table.add_column("Test Ret", justify="right")
        table.add_column("Test Sharpe", justify="right")
        
        for w in self.windows:
            if w.test_metrics is None:
                continue
            
            train_ret = float(w.train_metrics.total_return) if w.train_metrics else 0
            test_ret = float(w.test_metrics.total_return)
            
            train_color = "green" if train_ret > 0 else "red"
            test_color = "green" if test_ret > 0 else "red"
            
            # Format params compactly
            params_str = ", ".join(f"{k}={v}" for k, v in (w.best_params or {}).items())
            if len(params_str) > 25:
                params_str = params_str[:22] + "..."
            
            table.add_row(
                str(w.window_id),
                f"{format_date(w.train_start)}→{format_date(w.train_end)}",
                f"{format_date(w.test_start)}→{format_date(w.test_end)}",
                params_str,
                f"[{train_color}]{train_ret:+.1f}%[/{train_color}]",
                f"[{test_color}]{test_ret:+.1f}%[/{test_color}]",
                f"{w.test_metrics.sharpe_ratio:.2f}",
            )
        
        console.print(table)
        
        # Parameter stability
        console.print(f"\n[bold]Parameter Stability:[/bold]")
        all_params: dict[str, list] = {}
        for w in self.windows:
            if w.best_params:
                for k, v in w.best_params.items():
                    if k not in all_params:
                        all_params[k] = []
                    all_params[k].append(v)
        
        for param_name, values in all_params.items():
            unique = len(set(values))
            most_common = max(set(values), key=values.count)
            stability = values.count(most_common) / len(values) * 100
            console.print(f"  {param_name}: {unique} unique values, most common: {most_common} ({stability:.0f}%)")


class WalkForwardAnalyzer:
    """Walk-forward analysis engine.
    
    Performs rolling or anchored walk-forward optimization and validation.
    
    Example:
        analyzer = WalkForwardAnalyzer(
            strategy_class=SMACrossStrategy,
            param_ranges=SMACrossStrategy.PARAM_RANGES,
            backtest_config=config,
            train_period_days=180,
            test_period_days=30,
        )
        result = analyzer.run()
        result.print_summary()
    """
    
    def __init__(
        self,
        strategy_class: Type[BaseStrategy],
        param_ranges: list[ParameterRange],
        backtest_config: BacktestConfig,
        train_period_days: int = 180,
        test_period_days: int = 30,
        method: WalkForwardMethod = WalkForwardMethod.ROLLING,
        data_source: DataSource = DataSource.AUTO,
    ):
        """Initialize walk-forward analyzer.
        
        Args:
            strategy_class: Strategy class to analyze
            param_ranges: Parameter ranges for optimization
            backtest_config: Base backtest configuration
            train_period_days: Days in each training window
            test_period_days: Days in each test window
            method: ROLLING (fixed window) or ANCHORED (growing window)
            data_source: Data source for backtests
        """
        self.strategy_class = strategy_class
        self.param_ranges = param_ranges
        self.base_config = backtest_config
        self.train_period_days = train_period_days
        self.test_period_days = test_period_days
        self.method = method
        self.data_source = data_source
        self.console = Console()
    
    def _generate_windows(
        self,
        data_start: datetime,
        data_end: datetime,
    ) -> list[WalkForwardWindow]:
        """Generate walk-forward windows."""
        windows = []
        window_id = 1
        
        current_train_start = data_start
        
        while True:
            # Calculate window boundaries
            if self.method == WalkForwardMethod.ANCHORED:
                train_start = data_start  # Always start from beginning
            else:
                train_start = current_train_start
            
            train_end = current_train_start + timedelta(days=self.train_period_days)
            test_start = train_end
            test_end = test_start + timedelta(days=self.test_period_days)
            
            # Check if we have enough data
            if test_end > data_end:
                break
            
            windows.append(WalkForwardWindow(
                window_id=window_id,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
            ))
            
            # Move to next window
            current_train_start = test_start  # Non-overlapping test periods
            window_id += 1
        
        return windows
    
    def _optimize_window(
        self,
        window: WalkForwardWindow,
        metric: OptimizationMetric,
    ) -> tuple[dict[str, Any], BacktestMetrics]:
        """Optimize parameters for a training window."""
        config = BacktestConfig(
            symbol=self.base_config.symbol,
            timeframe=self.base_config.timeframe,
            start_date=window.train_start,
            end_date=window.train_end,
            initial_capital=self.base_config.initial_capital,
            leverage=self.base_config.leverage,
            commission_rate=self.base_config.commission_rate,
            slippage_rate=self.base_config.slippage_rate,
            position_size_pct=self.base_config.position_size_pct,
            stop_loss_pct=self.base_config.stop_loss_pct,
            take_profit_pct=self.base_config.take_profit_pct,
            max_drawdown_pct=self.base_config.max_drawdown_pct,
        )
        
        optimizer = GridSearchOptimizer(
            strategy_class=self.strategy_class,
            param_ranges=self.param_ranges,
            backtest_config=config,
            data_source=self.data_source,
        )
        
        # Suppress optimizer output
        optimizer.console = Console(quiet=True)
        
        summary = optimizer.run(metric=metric)
        
        return summary.best_result.params, summary.best_result.metrics
    
    def _validate_window(
        self,
        window: WalkForwardWindow,
        params: dict[str, Any],
    ) -> BacktestMetrics:
        """Validate parameters on test window."""
        config = BacktestConfig(
            symbol=self.base_config.symbol,
            timeframe=self.base_config.timeframe,
            start_date=window.test_start,
            end_date=window.test_end,
            initial_capital=self.base_config.initial_capital,
            leverage=self.base_config.leverage,
            commission_rate=self.base_config.commission_rate,
            slippage_rate=self.base_config.slippage_rate,
            position_size_pct=self.base_config.position_size_pct,
            stop_loss_pct=self.base_config.stop_loss_pct,
            take_profit_pct=self.base_config.take_profit_pct,
            max_drawdown_pct=self.base_config.max_drawdown_pct,
        )
        
        strategy = self.strategy_class(**params)
        engine = BacktestEngine(config, verbose=False, data_source=self.data_source)
        
        return engine.run(strategy)
    
    def run(
        self,
        metric: OptimizationMetric = OptimizationMetric.SHARPE_RATIO,
        data_start: Optional[datetime] = None,
        data_end: Optional[datetime] = None,
    ) -> WalkForwardResult:
        """Run walk-forward analysis.
        
        Args:
            metric: Metric to optimize for
            data_start: Start of data range (auto-detect if None)
            data_end: End of data range (auto-detect if None)
            
        Returns:
            WalkForwardResult with all window results
        """
        # Get data range
        if data_start is None or data_end is None:
            from backend.data.postgres import PostgresDatabase
            from backend.data.database import Database
            
            # Try to get range from data source
            try:
                with PostgresDatabase() as db:
                    range_data = db.get_data_range(
                        self.base_config.symbol,
                        self.base_config.timeframe.value,
                    )
                    if range_data:
                        data_start = data_start or range_data[0]
                        data_end = data_end or range_data[1]
            except Exception:
                pass
            
            if data_start is None or data_end is None:
                try:
                    with Database() as db:
                        range_data = db.get_data_range(
                            self.base_config.symbol,
                            self.base_config.timeframe,
                        )
                        if range_data:
                            data_start = data_start or range_data[0]
                            data_end = data_end or range_data[1]
                except Exception:
                    pass
        
        if data_start is None or data_end is None:
            raise ValueError("Could not determine data range. Specify data_start and data_end.")
        
        # Generate windows
        windows = self._generate_windows(data_start, data_end)
        
        if not windows:
            raise ValueError(
                f"Not enough data for walk-forward analysis. "
                f"Need at least {self.train_period_days + self.test_period_days} days."
            )
        
        self.console.print(f"\n[bold]🔄 Walk-Forward Analysis[/bold]")
        self.console.print(f"  Strategy: [cyan]{self.strategy_class.__name__}[/cyan]")
        self.console.print(f"  Symbol: {self.base_config.symbol} | Timeframe: {self.base_config.timeframe.value}")
        self.console.print(f"  Method: {self.method.value}")
        self.console.print(f"  Data range: {format_date(data_start)} → {format_date(data_end)} UTC")
        self.console.print(f"  Train: {self.train_period_days} days | Test: {self.test_period_days} days")
        self.console.print(f"  Windows: {len(windows)}")
        self.console.print(f"  Optimizing for: [cyan]{metric.value}[/cyan]")
        self.console.print()
        
        # Process each window
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
        ) as progress:
            task = progress.add_task("Processing windows...", total=len(windows))
            
            for window in windows:
                progress.console.print(
                    f"  Window {window.window_id}: "
                    f"Train {format_date(window.train_start)}→{format_date(window.train_end)}, "
                    f"Test {format_date(window.test_start)}→{format_date(window.test_end)}"
                )
                
                try:
                    # Optimize on training period
                    best_params, train_metrics = self._optimize_window(window, metric)
                    window.best_params = best_params
                    window.train_metrics = train_metrics
                    
                    # Validate on test period
                    test_metrics = self._validate_window(window, best_params)
                    window.test_metrics = test_metrics
                    
                    progress.console.print(
                        f"    → Params: {best_params}, "
                        f"Train: {train_metrics.total_return:+.1f}%, "
                        f"Test: [{'green' if test_metrics.total_return > 0 else 'red'}]"
                        f"{test_metrics.total_return:+.1f}%[/]"
                    )
                    
                except Exception as e:
                    progress.console.print(f"    → [red]Error: {e}[/red]")
                
                progress.advance(task)
        
        # Build result
        result = WalkForwardResult(
            strategy_name=self.strategy_class.__name__,
            symbol=self.base_config.symbol,
            timeframe=self.base_config.timeframe.value,
            method=self.method,
            optimization_metric=metric,
            train_period_days=self.train_period_days,
            test_period_days=self.test_period_days,
            total_windows=len(windows),
            windows=windows,
        )
        
        return result
