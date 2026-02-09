
"""Backtest CLI commands.

Commands for running and analyzing backtests.
"""

import importlib.util
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from backend.core.models import Timeframe
from backend.backtest.config import BacktestConfig
from backend.backtest.engine import BacktestEngine
from backend.strategies.base import BaseStrategy

app = typer.Typer(no_args_is_help=True)
console = Console()


def parse_timeframe(value: str) -> Timeframe:
    """Parse timeframe string to enum."""
    try:
        return Timeframe(value)
    except ValueError:
        valid = ", ".join(t.value for t in Timeframe)
        raise typer.BadParameter(f"Invalid timeframe '{value}'. Valid: {valid}")


def load_strategy(path: Path) -> BaseStrategy:
    """Dynamically load a strategy from a Python file."""
    if not path.exists():
        raise typer.BadParameter(f"Strategy file not found: {path}")
    
    # Load the module
    spec = importlib.util.spec_from_file_location("strategy_module", path)
    if spec is None or spec.loader is None:
        raise typer.BadParameter(f"Could not load strategy from {path}")
    
    module = importlib.util.module_from_spec(spec)
    sys.modules["strategy_module"] = module
    spec.loader.exec_module(module)
    
    # Find the strategy class
    strategy_class = None
    for name in dir(module):
        obj = getattr(module, name)
        if (isinstance(obj, type) and 
            issubclass(obj, BaseStrategy) and 
            obj is not BaseStrategy):
            strategy_class = obj
            break
    
    if strategy_class is None:
        raise typer.BadParameter(f"No BaseStrategy subclass found in {path}")
    
    return strategy_class()


@app.command("run")
def run_backtest(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair symbol"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Candlestick timeframe"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(1, "-l", "--leverage", help="Leverage multiplier"),
    commission: float = typer.Option(0.0004, "--commission", help="Commission rate"),
    stop_loss: Optional[float] = typer.Option(None, "--sl", help="Stop loss percentage (e.g., 0.02 = 2%)"),
    take_profit: Optional[float] = typer.Option(None, "--tp", help="Take profit percentage (e.g., 0.05 = 5%)"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress output"),
    data_source: str = typer.Option("auto", "--db", help="Data source: auto, postgres, duckdb"),
):
    """
    🔬 Run a backtest with the specified strategy.
    
    Examples:
        duo backtest run strategies/sma_cross.py -s BTCUSDT -t 1h
        duo backtest run my_strategy.py --capital 50000 --leverage 10
        duo backtest run my_strategy.py --db postgres  # Use PostgreSQL
        duo backtest run my_strategy.py --sl 0.02 --tp 0.05
    """
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    # Parse dates
    start_dt = datetime.fromisoformat(start) if start else None
    end_dt = datetime.fromisoformat(end) if end else None
    
    # Load strategy
    try:
        strat = load_strategy(strategy)
    except Exception as e:
        console.print(f"[red]❌ Failed to load strategy: {e}[/red]")
        raise typer.Exit(1)
    
    console.print(Panel.fit(
        f"[bold]Running Backtest[/bold]\n\n"
        f"Strategy: [cyan]{strat.name}[/cyan]\n"
        f"Symbol: [green]{symbol}[/green]\n"
        f"Timeframe: {tf.value}\n"
        f"Capital: ${capital:,.2f}\n"
        f"Leverage: {leverage}x",
        title="🔬 Backtest Configuration"
    ))
    
    # Create config
    config = BacktestConfig(
        symbol=symbol,
        timeframe=tf,
        start_date=start_dt,
        end_date=end_dt,
        initial_capital=Decimal(str(capital)),
        leverage=leverage,
        commission_rate=Decimal(str(commission)),
        stop_loss_pct=Decimal(str(stop_loss)) if stop_loss else None,
        take_profit_pct=Decimal(str(take_profit)) if take_profit else None,
    )
    
    # Parse data source
    from backend.backtest.engine import DataSource
    source_map = {"auto": DataSource.AUTO, "postgres": DataSource.POSTGRES, "duckdb": DataSource.DUCKDB}
    ds = source_map.get(data_source.lower(), DataSource.AUTO)
    
    # Run backtest
    try:
        engine = BacktestEngine(config, verbose=verbose, data_source=ds)
        metrics = engine.run(strat)
        
        # Print results
        console.print(metrics.summary())
        
        # Show charts
        from backend.backtest.charts import print_equity_curve, print_drawdown_chart
        print_equity_curve(metrics.equity_curve, console=console)
        print_drawdown_chart(metrics.equity_curve, console=console)
        
        # Save results
        from backend.backtest.results_db import ResultsDB
        with ResultsDB() as db:
            backtest_id = db.save_backtest(metrics, strat.name)
            console.print(f"\n[dim]Results saved with ID: {backtest_id}[/dim]")
        
    except ValueError as e:
        console.print(f"\n[red]❌ Backtest failed: {e}[/red]")
        console.print("[dim]Make sure you have data for this symbol/timeframe.[/dim]")
        console.print(f"[dim]Try: duo data fetch {symbol} -t {tf.value} --days 90[/dim]")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        raise typer.Exit(1)


@app.command("results")
def show_results(
    backtest_id: Optional[int] = typer.Argument(None, help="Backtest ID (latest if not specified)"),
):
    """
    📊 Show backtest results and metrics.
    """
    from backend.backtest.results_db import ResultsDB
    
    with ResultsDB() as db:
        if backtest_id:
            result = db.get_backtest(backtest_id)
            if not result:
                console.print(f"[red]Backtest {backtest_id} not found[/red]")
                raise typer.Exit(1)
            results = [result]
        else:
            results = db.list_backtests(limit=1)
            if not results:
                console.print("[yellow]No backtest results found.[/yellow]")
                return
        
        result = results[0]
        
        # Display results
        table = Table(title=f"📊 Backtest #{result['id']} Results")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", justify="right")
        
        table.add_row("Strategy", result['strategy_name'])
        table.add_row("Symbol", result['symbol'])
        table.add_row("Timeframe", result['timeframe'])
        table.add_row("Period", f"{result['start_date'][:10]} → {result['end_date'][:10]}")
        table.add_row("", "")
        table.add_row("Initial Capital", f"${result['initial_capital']:,.2f}")
        table.add_row("Final Capital", f"${result['final_capital']:,.2f}")
        
        ret_color = "green" if result['total_return'] >= 0 else "red"
        table.add_row("Total Return", f"[{ret_color}]{result['total_return']:+.2f}%[/{ret_color}]")
        table.add_row("", "")
        table.add_row("Total Trades", str(result['total_trades']))
        table.add_row("Win Rate", f"{result['win_rate']:.1f}%")
        table.add_row("Sharpe Ratio", f"{result['sharpe_ratio']:.2f}")
        table.add_row("Max Drawdown", f"{result['max_drawdown']:.2f}%")
        
        console.print(table)


@app.command("compare")
def compare_backtests(
    ids: list[int] = typer.Argument(..., help="Backtest IDs to compare"),
):
    """
    📈 Compare multiple backtest results side by side.
    """
    from backend.backtest.results_db import ResultsDB
    
    with ResultsDB() as db:
        results = []
        for bid in ids:
            result = db.get_backtest(bid)
            if result:
                results.append(result)
            else:
                console.print(f"[yellow]Backtest {bid} not found[/yellow]")
        
        if len(results) < 2:
            console.print("[red]Need at least 2 backtests to compare[/red]")
            raise typer.Exit(1)
        
        table = Table(title="📈 Strategy Comparison")
        table.add_column("Metric", style="cyan")
        
        for r in results:
            table.add_column(f"#{r['id']} {r['strategy_name'][:15]}", justify="right")
        
        # Add comparison rows
        metrics = [
            ("Symbol", "symbol", ""),
            ("Timeframe", "timeframe", ""),
            ("Total Return", "total_return", "%"),
            ("Net Profit", "net_profit", "$"),
            ("Total Trades", "total_trades", ""),
            ("Win Rate", "win_rate", "%"),
            ("Sharpe Ratio", "sharpe_ratio", ""),
            ("Sortino Ratio", "sortino_ratio", ""),
            ("Max Drawdown", "max_drawdown", "%"),
            ("Profit Factor", "profit_factor", ""),
        ]
        
        for label, key, suffix in metrics:
            row = [label]
            for r in results:
                val = r[key]
                if isinstance(val, float):
                    if suffix == "$":
                        formatted = f"${val:,.2f}"
                    elif suffix == "%":
                        color = "green" if val >= 0 else "red"
                        formatted = f"[{color}]{val:+.2f}%[/{color}]"
                    else:
                        formatted = f"{val:.2f}"
                else:
                    formatted = str(val)
                row.append(formatted)
            table.add_row(*row)
        
        console.print(table)


@app.command("list")
def list_backtests(
    limit: int = typer.Option(10, "-n", "--limit", help="Number of results to show"),
    symbol: Optional[str] = typer.Option(None, "-s", "--symbol", help="Filter by symbol"),
    strategy: Optional[str] = typer.Option(None, "--strategy", help="Filter by strategy name"),
):
    """
    📋 List recent backtest runs.
    """
    from backend.backtest.results_db import ResultsDB
    
    with ResultsDB() as db:
        results = db.list_backtests(symbol=symbol, strategy=strategy, limit=limit)
        
        if not results:
            console.print("[yellow]No backtest results found.[/yellow]")
            console.print("Run a backtest with [cyan]duo backtest run[/cyan] to get started.")
            return
        
        table = Table(title="📋 Recent Backtests")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Strategy", style="green")
        table.add_column("Symbol")
        table.add_column("TF")
        table.add_column("Date", style="dim")
        table.add_column("Return", justify="right")
        table.add_column("Sharpe", justify="right")
        table.add_column("Trades", justify="right")
        
        for r in results:
            ret_color = "green" if r['total_return'] >= 0 else "red"
            date_str = r['created_at'][:10] if r['created_at'] else "-"
            
            table.add_row(
                str(r['id']),
                r['strategy_name'][:20],
                r['symbol'],
                r['timeframe'],
                date_str,
                f"[{ret_color}]{r['total_return']:+.1f}%[/{ret_color}]",
                f"{r['sharpe_ratio']:.2f}",
                str(r['total_trades']),
            )
        
        console.print(table)


@app.command("best")
def best_backtests(
    metric: str = typer.Option("sharpe_ratio", "-m", "--metric", 
                               help="Metric to rank by (total_return, sharpe_ratio, win_rate)"),
    symbol: Optional[str] = typer.Option(None, "-s", "--symbol", help="Filter by symbol"),
    limit: int = typer.Option(10, "-n", "--limit", help="Number of results"),
):
    """
    🏆 Show best performing backtests.
    """
    from backend.backtest.results_db import ResultsDB
    
    with ResultsDB() as db:
        try:
            results = db.get_best_backtests(symbol=symbol, metric=metric, limit=limit)
        except ValueError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(1)
        
        if not results:
            console.print("[yellow]No backtest results found.[/yellow]")
            return
        
        table = Table(title=f"🏆 Top Backtests by {metric}")
        table.add_column("Rank", justify="right")
        table.add_column("ID", style="cyan")
        table.add_column("Strategy", style="green")
        table.add_column("Symbol")
        table.add_column(metric.replace("_", " ").title(), justify="right", style="yellow")
        table.add_column("Return", justify="right")
        
        for i, r in enumerate(results, 1):
            ret_color = "green" if r['total_return'] >= 0 else "red"
            metric_val = r[metric]
            
            table.add_row(
                f"#{i}",
                str(r['id']),
                r['strategy_name'][:20],
                r['symbol'],
                f"{metric_val:.2f}" if isinstance(metric_val, float) else str(metric_val),
                f"[{ret_color}]{r['total_return']:+.1f}%[/{ret_color}]",
            )
        
        console.print(table)


@app.command("optimize")
def optimize_strategy(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair symbol"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Candlestick timeframe"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    metric: str = typer.Option("sharpe_ratio", "-m", "--metric", 
                               help="Metric to optimize (sharpe_ratio, total_return, sortino_ratio, profit_factor)"),
    method: str = typer.Option("grid", "--method", help="Optimization method: grid, genetic"),
    generations: int = typer.Option(20, "-g", "--generations", help="Generations for genetic algo"),
    population: int = typer.Option(50, "-p", "--population", help="Population size for genetic algo"),
    data_source: str = typer.Option("auto", "--db", help="Data source: auto, postgres, duckdb"),
):
    """
    🎯 Optimize strategy parameters.
    
    Strategy must define PARAM_RANGES class attribute:
    
        class MyStrategy(BaseStrategy):
            PARAM_RANGES = [
                ParameterRange("fast_period", 5, 20, 5, int),
                ParameterRange("slow_period", 20, 50, 10, int),
            ]
    
    Examples:
        duo backtest optimize strategies/sma_cross.py -s BTCUSDT -t 4h
        duo backtest optimize my_strategy.py --method genetic -g 30 -p 100
        duo backtest optimize my_strategy.py -m total_return --db postgres
    """
    from backend.backtest.engine import DataSource
    from backend.backtest.optimizer import (
        GridSearchOptimizer, 
        GeneticOptimizer, 
        OptimizationMetric,
    )
    from backend.core.params import ParameterRange
    
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    # Parse dates
    start_dt = datetime.fromisoformat(start) if start else None
    end_dt = datetime.fromisoformat(end) if end else None
    
    # Load strategy class (not instance)
    strategy_path = strategy
    if not strategy_path.exists():
        console.print(f"[red]❌ Strategy file not found: {strategy_path}[/red]")
        raise typer.Exit(1)
    
    spec = importlib.util.spec_from_file_location("strategy_module", strategy_path)
    if spec is None or spec.loader is None:
        console.print(f"[red]❌ Could not load strategy from {strategy_path}[/red]")
        raise typer.Exit(1)
    
    module = importlib.util.module_from_spec(spec)
    sys.modules["strategy_module"] = module
    spec.loader.exec_module(module)
    
    # Find strategy class
    strategy_class = None
    for name in dir(module):
        obj = getattr(module, name)
        if (isinstance(obj, type) and 
            issubclass(obj, BaseStrategy) and 
            obj is not BaseStrategy):
            strategy_class = obj
            break
    
    if strategy_class is None:
        console.print(f"[red]❌ No BaseStrategy subclass found in {strategy_path}[/red]")
        raise typer.Exit(1)
    
    # Get parameter ranges
    if not hasattr(strategy_class, 'PARAM_RANGES') or strategy_class.PARAM_RANGES is None:
        console.print(f"[red]❌ Strategy must define PARAM_RANGES class attribute[/red]")
        console.print("[dim]Example:[/dim]")
        console.print("[dim]  PARAM_RANGES = [[/dim]")
        console.print("[dim]      ParameterRange('fast_period', 5, 20, 5, int),[/dim]")
        console.print("[dim]      ParameterRange('slow_period', 20, 50, 10, int),[/dim]")
        console.print("[dim]  ][/dim]")
        raise typer.Exit(1)
    
    param_ranges = strategy_class.PARAM_RANGES
    assert param_ranges is not None  # Type narrowing for Pylance
    
    # Parse optimization metric
    try:
        opt_metric = OptimizationMetric(metric)
    except ValueError:
        valid = ", ".join(m.value for m in OptimizationMetric)
        console.print(f"[red]❌ Invalid metric '{metric}'. Valid: {valid}[/red]")
        raise typer.Exit(1)
    
    # Parse data source
    source_map = {"auto": DataSource.AUTO, "postgres": DataSource.POSTGRES, "duckdb": DataSource.DUCKDB}
    ds = source_map.get(data_source.lower(), DataSource.AUTO)
    
    # Create config
    config = BacktestConfig(
        symbol=symbol,
        timeframe=tf,
        start_date=start_dt,
        end_date=end_dt,
        initial_capital=Decimal(str(capital)),
    )
    
    # Run optimization
    try:
        if method.lower() == "genetic":
            optimizer = GeneticOptimizer(
                strategy_class=strategy_class,
                param_ranges=param_ranges,
                backtest_config=config,
                data_source=ds,
                population_size=population,
                generations=generations,
            )
        else:  # grid search
            optimizer = GridSearchOptimizer(
                strategy_class=strategy_class,
                param_ranges=param_ranges,
                backtest_config=config,
                data_source=ds,
            )
        
        summary = optimizer.run(metric=opt_metric)
        summary.print_summary(console=console)
        
    except Exception as e:
        console.print(f"\n[red]❌ Optimization failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("walk-forward")
def walk_forward_analysis(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair symbol"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Candlestick timeframe"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    metric: str = typer.Option("sharpe_ratio", "-m", "--metric", 
                               help="Metric to optimize (sharpe_ratio, total_return, sortino_ratio)"),
    train_days: int = typer.Option(180, "--train", help="Training period in days"),
    test_days: int = typer.Option(30, "--test", help="Test period in days"),
    method: str = typer.Option("rolling", "--method", help="Window method: rolling, anchored"),
    data_source: str = typer.Option("auto", "--db", help="Data source: auto, postgres, duckdb"),
):
    """
    🔄 Run walk-forward analysis to validate strategy robustness.
    
    Walk-forward analysis divides data into multiple train/test windows,
    optimizing on each training period and validating on the test period.
    This helps detect overfitting.
    
    Examples:
        duo backtest walk-forward strategies/sma_cross.py -s BTCUSDT -t 4h
        duo backtest walk-forward my_strategy.py --train 90 --test 30
        duo backtest walk-forward my_strategy.py --method anchored
    """
    from backend.backtest.engine import DataSource
    from backend.backtest.optimizer import OptimizationMetric
    from backend.backtest.walk_forward import WalkForwardAnalyzer, WalkForwardMethod
    
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    # Load strategy class
    strategy_path = strategy
    if not strategy_path.exists():
        console.print(f"[red]❌ Strategy file not found: {strategy_path}[/red]")
        raise typer.Exit(1)
    
    spec = importlib.util.spec_from_file_location("strategy_module", strategy_path)
    if spec is None or spec.loader is None:
        console.print(f"[red]❌ Could not load strategy from {strategy_path}[/red]")
        raise typer.Exit(1)
    
    module = importlib.util.module_from_spec(spec)
    sys.modules["strategy_module"] = module
    spec.loader.exec_module(module)
    
    # Find strategy class
    strategy_class = None
    for name in dir(module):
        obj = getattr(module, name)
        if (isinstance(obj, type) and 
            issubclass(obj, BaseStrategy) and 
            obj is not BaseStrategy):
            strategy_class = obj
            break
    
    if strategy_class is None:
        console.print(f"[red]❌ No BaseStrategy subclass found in {strategy_path}[/red]")
        raise typer.Exit(1)
    
    # Get parameter ranges
    if not hasattr(strategy_class, 'PARAM_RANGES') or strategy_class.PARAM_RANGES is None:
        console.print(f"[red]❌ Strategy must define PARAM_RANGES for walk-forward analysis[/red]")
        raise typer.Exit(1)
    
    param_ranges = strategy_class.PARAM_RANGES
    assert param_ranges is not None  # Type narrowing for Pylance
    
    # Parse optimization metric
    try:
        opt_metric = OptimizationMetric(metric)
    except ValueError:
        valid = ", ".join(m.value for m in OptimizationMetric)
        console.print(f"[red]❌ Invalid metric '{metric}'. Valid: {valid}[/red]")
        raise typer.Exit(1)
    
    # Parse walk-forward method
    try:
        wf_method = WalkForwardMethod(method.lower())
    except ValueError:
        console.print(f"[red]❌ Invalid method '{method}'. Valid: rolling, anchored[/red]")
        raise typer.Exit(1)
    
    # Parse data source
    source_map = {"auto": DataSource.AUTO, "postgres": DataSource.POSTGRES, "duckdb": DataSource.DUCKDB}
    ds = source_map.get(data_source.lower(), DataSource.AUTO)
    
    # Create config
    config = BacktestConfig(
        symbol=symbol,
        timeframe=tf,
        initial_capital=Decimal(str(capital)),
    )
    
    # Run walk-forward analysis
    try:
        analyzer = WalkForwardAnalyzer(
            strategy_class=strategy_class,
            param_ranges=param_ranges,
            backtest_config=config,
            train_period_days=train_days,
            test_period_days=test_days,
            method=wf_method,
            data_source=ds,
        )
        
        result = analyzer.run(metric=opt_metric)
        result.print_summary(console=console)
        
    except Exception as e:
        console.print(f"\n[red]❌ Walk-forward analysis failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("monte-carlo")
def monte_carlo_simulation(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair symbol"),
    timeframe: str = typer.Option("1h", "-t", "--timeframe", help="Candlestick timeframe"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    simulations: int = typer.Option(1000, "-n", "--simulations", help="Number of simulations"),
    method: str = typer.Option("shuffle", "--method", help="Method: shuffle, resample"),
    data_source: str = typer.Option("auto", "--db", help="Data source: auto, postgres, duckdb"),
):
    """
    🎲 Run Monte Carlo simulation for risk analysis.
    
    Monte Carlo simulation generates thousands of possible equity curves
    by shuffling or resampling historical trades, providing:
    - Confidence intervals for returns and drawdowns
    - Probability of profit/loss
    - Risk of ruin estimates
    
    Methods:
        shuffle:  Randomly reorder trades (preserves trade characteristics)
        resample: Bootstrap resampling with replacement (more conservative)
    
    Examples:
        duo backtest monte-carlo strategies/sma_cross.py -s BTCUSDT
        duo backtest monte-carlo my_strategy.py -n 5000 --method resample
    """
    from backend.backtest.engine import DataSource
    from backend.backtest.monte_carlo import MonteCarloSimulator
    
    tf = parse_timeframe(timeframe)
    symbol = symbol.upper()
    
    # Parse dates
    start_dt = datetime.fromisoformat(start) if start else None
    end_dt = datetime.fromisoformat(end) if end else None
    
    # Load strategy
    try:
        strat = load_strategy(strategy)
    except Exception as e:
        console.print(f"[red]❌ Failed to load strategy: {e}[/red]")
        raise typer.Exit(1)
    
    # Parse data source
    source_map = {"auto": DataSource.AUTO, "postgres": DataSource.POSTGRES, "duckdb": DataSource.DUCKDB}
    ds = source_map.get(data_source.lower(), DataSource.AUTO)
    
    # Create config
    config = BacktestConfig(
        symbol=symbol,
        timeframe=tf,
        start_date=start_dt,
        end_date=end_dt,
        initial_capital=Decimal(str(capital)),
    )
    
    # Run backtest first
    try:
        console.print(f"[dim]Running backtest to collect trade data...[/dim]")
        engine = BacktestEngine(config, verbose=False, data_source=ds)
        metrics = engine.run(strat)
        
        console.print(f"[dim]Original backtest: {metrics.total_trades} trades, "
                     f"{metrics.total_return:+.2f}% return[/dim]")
        
        if metrics.total_trades < 10:
            console.print(f"[yellow]⚠️ Warning: Only {metrics.total_trades} trades. "
                         f"Monte Carlo results may not be statistically significant.[/yellow]")
        
        # Run Monte Carlo simulation
        simulator = MonteCarloSimulator(metrics)
        result = simulator.run(n_simulations=simulations, method=method)
        result.print_summary(console=console)
        
    except Exception as e:
        console.print(f"\n[red]❌ Monte Carlo simulation failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("surge-short")
def run_surge_short(
    start: str = typer.Option("2025-11-01", "--start", help="Start date (YYYY-MM-DD)"),
    end: str = typer.Option("2026-01-20", "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(4, "-l", "--leverage", help="Leverage multiplier"),
    position_pct: float = typer.Option(0.05, "--position-pct", help="Position size as % of capital"),
    max_positions: int = typer.Option(60, "--max-positions", help="Max concurrent positions"),
    max_daily: int = typer.Option(20, "--max-daily", help="Max entries per day"),
    threshold: float = typer.Option(10.0, "--threshold", help="Surge ratio threshold"),
    stop_loss: float = typer.Option(0.18, "--sl", help="Stop loss percentage"),
    strong_tp: float = typer.Option(0.33, "--strong-tp", help="Strong coin take profit"),
    medium_tp: float = typer.Option(0.21, "--medium-tp", help="Medium coin take profit"),
    weak_tp: float = typer.Option(0.10, "--weak-tp", help="Weak coin take profit"),
    max_hold: int = typer.Option(72, "--max-hold", help="Max hold time in hours"),
    no_filters: bool = typer.Option(False, "--no-filters", help="Disable risk filters"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV report"),
    output_dir: Optional[str] = typer.Option(None, "-o", "--output", help="Output directory for CSV"),
):
    """
    🔥 Run surge short backtest (signal-driven).
    
    Backtests the sell-volume surge shorting strategy using the SignalEngine.
    Scans for hourly sell volume surges and opens short positions.
    
    Features:
    - Multi-symbol concurrent positions
    - 3-tier dynamic take-profit (strong/medium/weak)
    - Pre-trade risk filters (premium index, entry gain)
    - Detailed CSV report (surgeshort.py compatible format)
    
    Examples:
        duo backtest surge-short --start 2025-11-01 --end 2026-01-20
        duo backtest surge-short --capital 50000 --leverage 4
        duo backtest surge-short --threshold 5 --max-positions 30
        duo backtest surge-short --no-csv  # Skip CSV generation
    """
    from pathlib import Path
    from backend.backtest.signal_engine import SignalEngine, SignalEngineConfig
    
    # Parse dates
    start_dt = datetime.fromisoformat(start).replace(tzinfo=None)
    start_dt = start_dt.replace(tzinfo=__import__('datetime').timezone.utc)
    end_dt = datetime.fromisoformat(end).replace(tzinfo=None)
    end_dt = end_dt.replace(tzinfo=__import__('datetime').timezone.utc)
    
    console.print(Panel.fit(
        f"[bold]Surge Short Backtest[/bold]\n\n"
        f"Period: [cyan]{start}[/cyan] → [cyan]{end}[/cyan]\n"
        f"Capital: ${capital:,.2f} @ {leverage}x leverage\n"
        f"Position Size: {position_pct*100:.1f}% per trade\n"
        f"Max Positions: {max_positions} concurrent\n"
        f"Max Daily Entries: {max_daily}\n"
        f"Surge Threshold: {threshold}x\n"
        f"Risk Filters: {'[red]DISABLED[/red]' if no_filters else '[green]ENABLED[/green]'}\n"
        f"CSV Report: {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
        title="🔥 Surge Short Strategy"
    ))
    
    # Create config
    config = SignalEngineConfig(
        initial_capital=Decimal(str(capital)),
        leverage=leverage,
        position_size_pct=Decimal(str(position_pct)),
        max_positions=max_positions,
        max_entries_per_day=max_daily,
        start_date=start_dt,
        end_date=end_dt,
        stop_loss_pct=Decimal(str(stop_loss)),
        strong_tp_pct=Decimal(str(strong_tp)),
        medium_tp_pct=Decimal(str(medium_tp)),
        weak_tp_pct=Decimal(str(weak_tp)),
        max_hold_hours=max_hold,
        surge_threshold=threshold,
    )
    
    try:
        # Run backtest
        engine = SignalEngine(config, verbose=verbose, enable_risk_filters=not no_filters)
        metrics = engine.run()
        
        # Generate detailed report
        if csv_report:
            out_path = Path(output_dir) if output_dir else None  # None → defaults to reports/
            csv_file = engine.generate_report(out_path)
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")
        else:
            # Just print summary
            engine.print_summary()
        
        console.print("\n[green]✅ Backtest completed![/green]")
        
    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


@app.command("surge-short-v2")
def run_surge_short_v2(
    start: str = typer.Option("2025-11-01", "--start", help="Start date (YYYY-MM-DD)"),
    end: str = typer.Option("2026-01-20", "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(4, "-l", "--leverage", help="Leverage multiplier"),
    position_pct: float = typer.Option(0.05, "--position-pct", help="Position size as % of capital"),
    max_positions: int = typer.Option(20, "--max-positions", help="Max concurrent positions"),
    max_daily: int = typer.Option(10, "--max-daily", help="Max entries per day"),
    threshold: float = typer.Option(10.0, "--threshold", help="Surge ratio threshold"),
    stop_loss: float = typer.Option(18.0, "--sl", help="Stop loss percentage (e.g. 18)"),
    strong_tp: float = typer.Option(33.0, "--strong-tp", help="Strong coin take profit %"),
    medium_tp: float = typer.Option(21.0, "--medium-tp", help="Medium coin take profit %"),
    weak_tp: float = typer.Option(10.0, "--weak-tp", help="Weak coin take profit %"),
    max_hold: int = typer.Option(72, "--max-hold", help="Max hold time in hours"),
    # V2 specific options
    enable_12h_early_stop: bool = typer.Option(True, "--12h-early-stop/--no-12h-early-stop", help="Enable 12h early stop"),
    early_stop_12h_threshold: float = typer.Option(0.037, "--12h-threshold", help="12h early stop price-change threshold"),
    enable_weak_24h_exit: bool = typer.Option(False, "--weak-24h-exit/--no-weak-24h-exit", help="Enable 24h weak observing mode"),
    enable_max_gain_24h: bool = typer.Option(False, "--max-gain-24h/--no-max-gain-24h", help="Enable 24h max-gain exit"),
    # Risk filter toggles
    no_filters: bool = typer.Option(False, "--no-filters", help="Disable all risk filters"),
    enable_cvd: bool = typer.Option(False, "--cvd/--no-cvd", help="Enable CVD new-low filter"),
    enable_buy_sell_ratio: bool = typer.Option(True, "--bsr/--no-bsr", help="Enable buy/sell ratio filter"),
    enable_entry_gain: bool = typer.Option(True, "--entry-gain/--no-entry-gain", help="Enable entry gain range filter"),
    # Output
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV report"),
    output_dir: Optional[str] = typer.Option(None, "-o", "--output", help="Output directory for CSV"),
):
    """
    🔥 Run surge short V2 backtest (5-min precision).

    Enhanced version with:
    - 5-minute K-line precision entry/exit
    - 2h / 12h dynamic take-profit re-evaluation
    - 12h early-stop mechanism
    - Observing mode (virtual tracking after weak 24h)
    - V2 risk filters (buy/sell ratio, consecutive buy, entry gain range)

    Examples:
        duo backtest surge-short-v2 --start 2025-11-01 --end 2026-02-08
        duo backtest surge-short-v2 --capital 50000 --sl 18 --strong-tp 33
        duo backtest surge-short-v2 --no-12h-early-stop --weak-24h-exit
        duo backtest surge-short-v2 --no-filters  # Disable all risk filters
    """
    from pathlib import Path
    from backend.backtest.signal_engine_v2 import SignalEngineV2, SignalEngineV2Config
    from backend.backtest.risk_filters import RiskFilterConfig

    # Parse dates
    start_dt = datetime.fromisoformat(start).replace(tzinfo=__import__('datetime').timezone.utc)
    end_dt = datetime.fromisoformat(end).replace(tzinfo=__import__('datetime').timezone.utc)

    # Build risk filter config
    rf_config = RiskFilterConfig(
        enable_cvd_new_low_filter=enable_cvd,
        enable_buy_sell_ratio_filter=enable_buy_sell_ratio,
        enable_entry_gain_filter=enable_entry_gain,
    )

    console.print(Panel.fit(
        f"[bold]Surge Short V2 Backtest[/bold]\n\n"
        f"Period: [cyan]{start}[/cyan] → [cyan]{end}[/cyan]\n"
        f"Capital: ${capital:,.2f} @ {leverage}x leverage\n"
        f"Position Size: {position_pct*100:.1f}% per trade\n"
        f"Max Positions: {max_positions} concurrent\n"
        f"Stop Loss: {stop_loss}%  |  TP: {strong_tp}/{medium_tp}/{weak_tp}%\n"
        f"12h Early Stop: {'[green]ON[/green]' if enable_12h_early_stop else '[red]OFF[/red]'} "
        f"(threshold: {early_stop_12h_threshold*100:.1f}%)\n"
        f"24h Weak Exit: {'[green]ON[/green]' if enable_weak_24h_exit else '[red]OFF[/red]'}\n"
        f"Risk Filters: {'[red]DISABLED[/red]' if no_filters else '[green]ENABLED[/green]'}\n"
        f"CSV Report: {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
        title="🔥 Surge Short V2 Strategy"
    ))

    config = SignalEngineV2Config(
        initial_capital=Decimal(str(capital)),
        leverage=leverage,
        position_size_pct=Decimal(str(position_pct)),
        max_positions=max_positions,
        max_entries_per_day=max_daily,
        start_date=start_dt,
        end_date=end_dt,
        stop_loss_pct=stop_loss,
        strong_tp_pct=strong_tp,
        medium_tp_pct=medium_tp,
        weak_tp_pct=weak_tp,
        max_hold_hours=max_hold,
        surge_threshold=threshold,
        enable_12h_early_stop=enable_12h_early_stop,
        early_stop_12h_threshold=early_stop_12h_threshold,
        enable_weak_24h_exit=enable_weak_24h_exit,
        enable_max_gain_24h_exit=enable_max_gain_24h,
        enable_risk_filters=not no_filters,
        risk_filter_config=rf_config if not no_filters else None,
    )

    try:
        engine = SignalEngineV2(config, verbose=verbose)
        metrics = engine.run()

        if csv_report:
            out_path = Path(output_dir) if output_dir else None  # None → defaults to reports/
            csv_file = engine.generate_report(out_path)
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")
        else:
            engine.print_summary()

        console.print("\n[green]✅ V2 Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


@app.command("surge-short-unified")
def run_surge_short_unified(
    mode: str = typer.Option("v2", "--mode", help="Engine mode: v1 or v2"),
    start: str = typer.Option("2025-11-01", "--start", help="Start date (YYYY-MM-DD)"),
    end: str = typer.Option("2026-01-20", "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(4, "-l", "--leverage", help="Leverage multiplier"),
    position_pct: float = typer.Option(0.05, "--position-pct", help="Position size as % of capital"),
    max_positions: int = typer.Option(20, "--max-positions", help="Max concurrent positions"),
    max_daily: int = typer.Option(10, "--max-daily", help="Max entries per day"),
    threshold: float = typer.Option(10.0, "--threshold", help="Surge ratio threshold"),
    stop_loss: float = typer.Option(18.0, "--sl", help="Stop loss percentage"),
    strong_tp: float = typer.Option(33.0, "--strong-tp", help="Strong coin take profit %"),
    medium_tp: float = typer.Option(21.0, "--medium-tp", help="Medium coin take profit %"),
    weak_tp: float = typer.Option(10.0, "--weak-tp", help="Weak coin take profit %"),
    max_hold: int = typer.Option(72, "--max-hold", help="Max hold time in hours"),
    enable_12h_early_stop: bool = typer.Option(True, "--12h-early-stop/--no-12h-early-stop", help="Enable 12h early stop"),
    early_stop_12h_threshold: float = typer.Option(0.037, "--12h-threshold", help="12h early stop price-change threshold"),
    enable_weak_24h_exit: bool = typer.Option(False, "--weak-24h-exit/--no-weak-24h-exit", help="Enable 24h weak observing mode"),
    enable_max_gain_24h: bool = typer.Option(False, "--max-gain-24h/--no-max-gain-24h", help="Enable 24h max-gain exit"),
    no_filters: bool = typer.Option(False, "--no-filters", help="Disable all risk filters"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV report"),
    output_dir: Optional[str] = typer.Option(None, "-o", "--output", help="Output directory for CSV"),
):
    """
    🚀 Run unified surge short backtest (V1/V2 parameterized).
    """
    from pathlib import Path
    from backend.backtest.surge_short_engine import SurgeShortEngine, SurgeShortEngineConfig
    from backend.backtest.risk_filters import RiskFilterConfig

    # Parse dates
    start_dt = datetime.fromisoformat(start).replace(tzinfo=__import__('datetime').timezone.utc)
    end_dt = datetime.fromisoformat(end).replace(tzinfo=__import__('datetime').timezone.utc)

    # Build risk filter config
    rf_config = RiskFilterConfig() if not no_filters else None

    console.print(Panel.fit(
        f"[bold]Surge Short Unified Backtest[/bold]\n\n"
        f"Mode: [cyan]{mode.upper()}[/cyan]\n"
        f"Period: [cyan]{start}[/cyan] → [cyan]{end}[/cyan]\n"
        f"Capital: ${capital:,.2f} @ {leverage}x leverage\n"
        f"Position Size: {position_pct*100:.1f}% per trade\n"
        f"Max Positions: {max_positions} concurrent\n"
        f"Stop Loss: {stop_loss}%  |  TP: {strong_tp}/{medium_tp}/{weak_tp}%\n"
        f"12h Early Stop: {'[green]ON[/green]' if enable_12h_early_stop else '[red]OFF[/red]'} "
        f"(threshold: {early_stop_12h_threshold*100:.1f}%)\n"
        f"24h Weak Exit: {'[green]ON[/green]' if enable_weak_24h_exit else '[red]OFF[/red]'}\n"
        f"Risk Filters: {'[red]DISABLED[/red]' if no_filters else '[green]ENABLED[/green]'}\n"
        f"CSV Report: {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
        title="🚀 Surge Short Unified Engine"
    ))

    config = SurgeShortEngineConfig(
        mode=mode,
        initial_capital=Decimal(str(capital)),
        leverage=leverage,
        position_size_pct=Decimal(str(position_pct)),
        max_positions=max_positions,
        max_entries_per_day=max_daily,
        start_date=start_dt,
        end_date=end_dt,
        stop_loss_pct=stop_loss,
        strong_tp_pct=strong_tp,
        medium_tp_pct=medium_tp,
        weak_tp_pct=weak_tp,
        max_hold_hours=max_hold,
        surge_threshold=threshold,
        enable_12h_early_stop=enable_12h_early_stop,
        early_stop_12h_threshold=early_stop_12h_threshold,
        enable_weak_24h_exit=enable_weak_24h_exit,
        enable_max_gain_24h_exit=enable_max_gain_24h,
        enable_risk_filters=not no_filters,
        risk_filter_config=rf_config,
    )

    try:
        engine = SurgeShortEngine(config, verbose=verbose)
        metrics = engine.run()

        if csv_report:
            out_path = Path(output_dir) if output_dir else None
            csv_file = engine.generate_report(out_path)
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")
        else:
            engine.print_summary()

        console.print("\n[green]✅ Unified Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)
