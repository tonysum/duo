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
        if isinstance(obj, type) and issubclass(obj, BaseStrategy) and obj is not BaseStrategy:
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
    stop_loss: Optional[float] = typer.Option(
        None, "--sl", help="Stop loss percentage (e.g., 0.02 = 2%)"
    ),
    take_profit: Optional[float] = typer.Option(
        None, "--tp", help="Take profit percentage (e.g., 0.05 = 5%)"
    ),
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

    console.print(
        Panel.fit(
            f"[bold]Running Backtest[/bold]\n\n"
            f"Strategy: [cyan]{strat.name}[/cyan]\n"
            f"Symbol: [green]{symbol}[/green]\n"
            f"Timeframe: {tf.value}\n"
            f"Capital: ${capital:,.2f}\n"
            f"Leverage: {leverage}x",
            title="🔬 Backtest Configuration",
        )
    )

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

    source_map = {
        "auto": DataSource.AUTO,
        "postgres": DataSource.POSTGRES,
        "duckdb": DataSource.DUCKDB,
    }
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

        table.add_row("Strategy", result["strategy_name"])
        table.add_row("Symbol", result["symbol"])
        table.add_row("Timeframe", result["timeframe"])
        table.add_row("Period", f"{result['start_date'][:10]} → {result['end_date'][:10]}")
        table.add_row("", "")
        table.add_row("Initial Capital", f"${result['initial_capital']:,.2f}")
        table.add_row("Final Capital", f"${result['final_capital']:,.2f}")

        ret_color = "green" if result["total_return"] >= 0 else "red"
        table.add_row("Total Return", f"[{ret_color}]{result['total_return']:+.2f}%[/{ret_color}]")
        table.add_row("", "")
        table.add_row("Total Trades", str(result["total_trades"]))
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
            ret_color = "green" if r["total_return"] >= 0 else "red"
            date_str = r["created_at"][:10] if r["created_at"] else "-"

            table.add_row(
                str(r["id"]),
                r["strategy_name"][:20],
                r["symbol"],
                r["timeframe"],
                date_str,
                f"[{ret_color}]{r['total_return']:+.1f}%[/{ret_color}]",
                f"{r['sharpe_ratio']:.2f}",
                str(r["total_trades"]),
            )

        console.print(table)


@app.command("best")
def best_backtests(
    metric: str = typer.Option(
        "sharpe_ratio",
        "-m",
        "--metric",
        help="Metric to rank by (total_return, sharpe_ratio, win_rate)",
    ),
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
            ret_color = "green" if r["total_return"] >= 0 else "red"
            metric_val = r[metric]

            table.add_row(
                f"#{i}",
                str(r["id"]),
                r["strategy_name"][:20],
                r["symbol"],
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
    metric: str = typer.Option(
        "sharpe_ratio",
        "-m",
        "--metric",
        help="Metric to optimize (sharpe_ratio, total_return, sortino_ratio, profit_factor)",
    ),
    method: str = typer.Option("grid", "--method", help="Optimization method: grid, genetic"),
    generations: int = typer.Option(20, "-g", "--generations", help="Generations for genetic algo"),
    population: int = typer.Option(
        50, "-p", "--population", help="Population size for genetic algo"
    ),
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
        if isinstance(obj, type) and issubclass(obj, BaseStrategy) and obj is not BaseStrategy:
            strategy_class = obj
            break

    if strategy_class is None:
        console.print(f"[red]❌ No BaseStrategy subclass found in {strategy_path}[/red]")
        raise typer.Exit(1)

    # Get parameter ranges
    if not hasattr(strategy_class, "PARAM_RANGES") or strategy_class.PARAM_RANGES is None:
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
    source_map = {
        "auto": DataSource.AUTO,
        "postgres": DataSource.POSTGRES,
        "duckdb": DataSource.DUCKDB,
    }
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
    metric: str = typer.Option(
        "sharpe_ratio",
        "-m",
        "--metric",
        help="Metric to optimize (sharpe_ratio, total_return, sortino_ratio)",
    ),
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
        if isinstance(obj, type) and issubclass(obj, BaseStrategy) and obj is not BaseStrategy:
            strategy_class = obj
            break

    if strategy_class is None:
        console.print(f"[red]❌ No BaseStrategy subclass found in {strategy_path}[/red]")
        raise typer.Exit(1)

    # Get parameter ranges
    if not hasattr(strategy_class, "PARAM_RANGES") or strategy_class.PARAM_RANGES is None:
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
    source_map = {
        "auto": DataSource.AUTO,
        "postgres": DataSource.POSTGRES,
        "duckdb": DataSource.DUCKDB,
    }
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
    source_map = {
        "auto": DataSource.AUTO,
        "postgres": DataSource.POSTGRES,
        "duckdb": DataSource.DUCKDB,
    }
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

        console.print(
            f"[dim]Original backtest: {metrics.total_trades} trades, "
            f"{metrics.total_return:+.2f}% return[/dim]"
        )

        if metrics.total_trades < 10:
            console.print(
                f"[yellow]⚠️ Warning: Only {metrics.total_trades} trades. "
                f"Monte Carlo results may not be statistically significant.[/yellow]"
            )

        # Run Monte Carlo simulation
        simulator = MonteCarloSimulator(metrics)
        result = simulator.run(n_simulations=simulations, method=method)
        result.print_summary(console=console)

    except Exception as e:
        console.print(f"\n[red]❌ Monte Carlo simulation failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("surge-short-unified")
def run_surge_short_unified(
    mode: str = typer.Option("v2", "--mode", help="Engine mode: v1 or v2"),
    start: str = typer.Option("2025-11-01", "--start", help="Start date (YYYY-MM-DD)"),
    end: str = typer.Option("2026-01-20", "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(4, "-l", "--leverage", help="Leverage multiplier"),
    position_pct: float = typer.Option(
        0.05, "--position-pct", help="Position size as % of capital"
    ),
    max_positions: int = typer.Option(20, "--max-positions", help="Max concurrent positions"),
    max_daily: int = typer.Option(10, "--max-daily", help="Max entries per day"),
    threshold: float = typer.Option(10.0, "--threshold", help="Surge ratio threshold"),
    stop_loss: float = typer.Option(18.0, "--sl", help="Stop loss percentage"),
    strong_tp: float = typer.Option(33.0, "--strong-tp", help="Strong coin take profit %"),
    medium_tp: float = typer.Option(21.0, "--medium-tp", help="Medium coin take profit %"),
    weak_tp: float = typer.Option(10.0, "--weak-tp", help="Weak coin take profit %"),
    max_hold: int = typer.Option(72, "--max-hold", help="Max hold time in hours"),
    enable_12h_early_stop: bool = typer.Option(
        True, "--12h-early-stop/--no-12h-early-stop", help="Enable 12h early stop"
    ),
    early_stop_12h_threshold: float = typer.Option(
        0.037, "--12h-threshold", help="12h early stop price-change threshold"
    ),
    enable_weak_24h_exit: bool = typer.Option(
        False, "--weak-24h-exit/--no-weak-24h-exit", help="Enable 24h weak observing mode"
    ),
    enable_max_gain_24h: bool = typer.Option(
        False, "--max-gain-24h/--no-max-gain-24h", help="Enable 24h max-gain exit"
    ),
    no_filters: bool = typer.Option(False, "--no-filters", help="Disable all risk filters"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV report"),
    output_dir: Optional[str] = typer.Option(
        None, "-o", "--output", help="Output directory for CSV"
    ),
):
    """
    🚀 Run unified surge short backtest (V1/V2 parameterized).
    """
    from pathlib import Path
    from backend.backtest.surge_short_engine import SurgeShortEngine, SurgeShortEngineConfig
    from backend.backtest.risk_filters import RiskFilterConfig
    from backend.strategies.surge_short_signal import SurgeShortSignalStrategy

    # Parse dates
    start_dt = datetime.fromisoformat(start).replace(tzinfo=__import__("datetime").timezone.utc)
    end_dt = datetime.fromisoformat(end).replace(tzinfo=__import__("datetime").timezone.utc)

    # Build risk filter config
    rf_config = RiskFilterConfig() if not no_filters else None

    console.print(
        Panel.fit(
            f"[bold]Surge Short Unified Backtest[/bold]\n\n"
            f"Mode: [cyan]{mode.upper()}[/cyan]\n"
            f"Period: [cyan]{start}[/cyan] → [cyan]{end}[/cyan]\n"
            f"Capital: ${capital:,.2f} @ {leverage}x leverage\n"
            f"Position Size: {position_pct * 100:.1f}% per trade\n"
            f"Max Positions: {max_positions} concurrent\n"
            f"Stop Loss: {stop_loss}%  |  TP: {strong_tp}/{medium_tp}/{weak_tp}%\n"
            f"12h Early Stop: {'[green]ON[/green]' if enable_12h_early_stop else '[red]OFF[/red]'} "
            f"(threshold: {early_stop_12h_threshold * 100:.1f}%)\n"
            f"24h Weak Exit: {'[green]ON[/green]' if enable_weak_24h_exit else '[red]OFF[/red]'}\n"
            f"Risk Filters: {'[red]DISABLED[/red]' if no_filters else '[green]ENABLED[/green]'}\n"
            f"CSV Report: {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
            title="🚀 Surge Short Unified Engine",
        )
    )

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

    # Create strategy (new pluggable interface)
    strategy = SurgeShortSignalStrategy(mode=mode)

    try:
        engine = SurgeShortEngine(config, verbose=verbose, strategy=strategy)
        metrics = engine.run()

        if csv_report:
            out_path = Path(output_dir) if output_dir else None
            csv_file = engine.generate_report(out_path, strategy_name="surge_short")
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")
        else:
            engine.print_summary()

        console.print("\n[green]✅ Unified Backtest completed![/green]")

        # Save results to database
        from backend.backtest.results_db import ResultsDB

        with ResultsDB() as db:
            backtest_id = db.save_backtest(metrics, "SurgeShortUnified")
            console.print(f"\n[dim]Results saved with ID: {backtest_id}[/dim]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback

        traceback.print_exc()
        raise typer.Exit(1)


@app.command("hm1l")
def run_hm1l(
    start: str = typer.Option("2025-11-01", "--start", help="Start date (YYYY-MM-DD)"),
    end: str = typer.Option("2026-02-07", "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    leverage: int = typer.Option(3, "-l", "--leverage", help="Leverage multiplier"),
    position_pct: float = typer.Option(
        0.1, "--position-pct", help="Position size as %% of capital"
    ),
    max_positions: int = typer.Option(10, "--max-positions", help="Max concurrent positions"),
    max_daily: int = typer.Option(6, "--max-daily", help="Max entries per day"),
    threshold: float = typer.Option(10.0, "--threshold", help="Surge ratio threshold"),
    surge_max: float = typer.Option(14008.0, "--surge-max", help="Surge ratio upper limit"),
    stop_loss: float = typer.Option(18.0, "--sl", help="Stop loss percentage"),
    strong_tp: float = typer.Option(33.0, "--strong-tp", help="Strong coin take profit %%"),
    medium_tp: float = typer.Option(21.0, "--medium-tp", help="Medium coin take profit %%"),
    weak_tp: float = typer.Option(10.0, "--weak-tp", help="Weak coin take profit %%"),
    max_hold: int = typer.Option(72, "--max-hold", help="Max hold time in hours"),
    enable_12h_early_stop: bool = typer.Option(
        True, "--12h-early-stop/--no-12h-early-stop", help="Enable 12h early stop"
    ),
    early_stop_12h_threshold: float = typer.Option(
        0.037, "--12h-threshold", help="12h early stop price-change threshold"
    ),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV report"),
    enable_logs: bool = typer.Option(True, "--enable-logs/--no-logs", help="Enable log file generation"),
    output_dir: Optional[str] = typer.Option(
        None, "-o", "--output", help="Output directory for CSV"
    ),
):
    """
    🚀 Run HM1L backtest (sell-volume-surge short strategy).

    Uses HM1LSignalStrategy with the surge short engine.
    HM1L defaults: 3x leverage, 10% position size, 10 max positions, no commission.
    """
    from pathlib import Path
    from backend.backtest.surge_short_engine import SurgeShortEngine, SurgeShortEngineConfig
    from backend.strategies.hm1l_signal import HM1LSignalStrategy

    # Parse dates (支持 2025-12-5 和 2025-12-05 两种格式)
    def normalize_date(date_str: str) -> str:
        """将日期字符串标准化为 YYYY-MM-DD 格式"""
        parts = date_str.split('-')
        if len(parts) == 3:
            year, month, day = parts
            return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
        return date_str
    
    start_dt = datetime.fromisoformat(normalize_date(start)).replace(tzinfo=__import__("datetime").timezone.utc)
    end_dt = datetime.fromisoformat(normalize_date(end)).replace(tzinfo=__import__("datetime").timezone.utc)

    console.print(
        Panel.fit(
            f"[bold]HM1L Backtest[/bold]\n\n"
            f"Strategy: [cyan]Sell-Volume-Surge Short[/cyan]\n"
            f"Period: [cyan]{start}[/cyan] → [cyan]{end}[/cyan]\n"
            f"Capital: ${capital:,.2f} @ {leverage}x leverage\n"
            f"Position Size: {position_pct * 100:.1f}% per trade\n"
            f"Max Positions: {max_positions} concurrent\n"
            f"Stop Loss: {stop_loss}%  |  TP: {strong_tp}/{medium_tp}/{weak_tp}%\n"
            f"Surge: {threshold}x ~ {surge_max}x\n"
            f"12h Early Stop: {'[green]ON[/green]' if enable_12h_early_stop else '[red]OFF[/red]'} "
            f"(threshold: {early_stop_12h_threshold * 100:.1f}%)\n"
            f"Entry Gain Filter: [-3.0%, +1.6%]\n"
            f"Commission: [green]0%[/green]\n"
            f"CSV Report: {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
            title="🚀 HM1L Engine",
        )
    )

    config = SurgeShortEngineConfig(
        mode="v2",
        initial_capital=Decimal(str(capital)),
        leverage=leverage,
        position_size_pct=Decimal(str(position_pct)),
        max_positions=max_positions,
        max_entries_per_day=max_daily,
        max_position_value_ratio=0.30,  # hm1l: 30%
        min_capital_ratio=0.20,  # hm1l: 20%
        commission_rate=Decimal("0"),  # hm1l: no commission
        start_date=start_dt,
        end_date=end_dt,
        stop_loss_pct=stop_loss,
        strong_tp_pct=strong_tp,
        medium_tp_pct=medium_tp,
        weak_tp_pct=weak_tp,
        max_hold_hours=max_hold,
        surge_threshold=threshold,
        surge_max_multiple=surge_max,  # hm1l: 14008
        enable_12h_early_stop=enable_12h_early_stop,
        early_stop_12h_threshold=early_stop_12h_threshold,
        enable_weak_24h_exit=False,
        enable_max_gain_24h_exit=False,
        enable_risk_filters=False,
        log_dir="logs" if enable_logs else None,  # Enable logging if flag is set
    )

    strategy = HM1LSignalStrategy()

    try:
        engine = SurgeShortEngine(config, verbose=verbose, strategy=strategy)
        metrics = engine.run()

        if csv_report:
            out_path = Path(output_dir) if output_dir else None
            csv_file = engine.generate_report(out_path, strategy_name="hm1l")
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")
        else:
            engine.print_summary()

        console.print("\n[green]✅ HM1L Backtest completed![/green]")

        # Save results to database
        from backend.backtest.results_db import ResultsDB

        with ResultsDB() as db:
            backtest_id = db.save_backtest(metrics, "HM1L")
            console.print(f"\n[dim]Results saved with ID: {backtest_id}[/dim]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback

        traceback.print_exc()
        raise typer.Exit(1)


@app.command("funding-arb")
def run_funding_arb(
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair symbol"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date (YYYY-MM-DD)"),
    capital: float = typer.Option(10000.0, "-c", "--capital", help="Initial capital"),
    entry_threshold: float = typer.Option(0.001, "--entry-threshold", help="Entry avg funding rate threshold (e.g. 0.001 = 0.1% per 8h)"),
    exit_threshold: float = typer.Option(0.0003, "--exit-threshold", help="Exit avg funding rate threshold"),
    max_hold: int = typer.Option(30, "--max-hold", help="Max hold periods (8h each, default 30 ≈ 10 days)"),
    basis_limit: float = typer.Option(0.02, "--basis-limit", help="Max basis spread change before exit (e.g. 0.02 = 2%)"),
    lookback: int = typer.Option(3, "--lookback", help="Periods to average for entry/exit rate decision"),
    position_pct: float = typer.Option(0.2, "--position-pct", help="Position size as fraction of capital (e.g. 0.2 = 20%)"),
    max_positions: int = typer.Option(5, "--max-positions", help="Max concurrent arb positions"),
    commission: float = typer.Option(0.0004, "--commission", help="Taker commission rate per side (e.g. 0.0004 = 0.04%)"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Generate CSV trade report"),
    output_dir: Optional[str] = typer.Option(None, "-o", "--output", help="Output directory for CSV"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show progress"),
):
    """
    💰 Run Delta-neutral funding rate arbitrage backtest.

    Simulates true Delta-neutral arb: BUY spot + SHORT perp simultaneously.
    Earns funding payments every 8h when funding rate is positive (forward arb).
    Exits when rate normalizes, max hold reached, or basis spread blows up.

    Examples:
        duo backtest funding-arb -s BTCUSDT --start 2025-11-01 --end 2026-01-01
        duo backtest funding-arb -s ETHUSDT --entry-threshold 0.002 --max-hold 15
    """
    import asyncio
    from pathlib import Path
    from backend.backtest.funding_arb_engine import (
        FundingArbEngine,
        FundingArbEngineConfig,
        FundingRateRecord,
    )

    symbol = symbol.upper()

    # Parse dates
    start_dt = (
        datetime.fromisoformat(start).replace(tzinfo=__import__('datetime').timezone.utc)
        if start else None
    )
    end_dt = (
        datetime.fromisoformat(end).replace(tzinfo=__import__('datetime').timezone.utc)
        if end else None
    )

    console.print(Panel.fit(
        f"[bold]Delta-Neutral Funding Rate Arbitrage[/bold]\n\n"
        f"Symbol:         [cyan]{symbol}[/cyan]\n"
        f"Period:         [cyan]{start or 'auto'}[/cyan] → [cyan]{end or 'auto'}[/cyan]\n"
        f"Capital:        ${capital:,.2f}\n"
        f"Position Size:  {position_pct*100:.0f}% per arb\n"
        f"Max Positions:  {max_positions} concurrent\n"
        f"Entry Rate:     >{entry_threshold*100:.3f}% avg (3-period)\n"
        f"Exit Rate:      <{exit_threshold*100:.3f}% avg\n"
        f"Max Hold:       {max_hold} periods (~{max_hold*8/24:.0f} days)\n"
        f"Basis Limit:    {basis_limit*100:.1f}% spread change\n"
        f"Commission:     {commission*100:.3f}% per side\n"
        f"CSV Report:     {'[green]YES[/green]' if csv_report else '[yellow]NO[/yellow]'}",
        title="💰 Delta-Neutral Funding Arb"
    ))

    # Fetch funding rate data from Binance API (with pagination)
    async def fetch_funding_rates() -> list[FundingRateRecord]:
        from backend.models.client import BinanceFuturesClient

        console.print(f"[dim]Fetching funding rate history for {symbol}...[/dim]")

        # Binance API returns max 1000 records per call (≈333 days of 8h data).
        # Paginate by advancing start_ms to the last record's time + 1ms.
        all_records: list[FundingRateRecord] = []
        batch_start_ms = int(start_dt.timestamp() * 1000) if start_dt else None
        end_ms = int(end_dt.timestamp() * 1000) if end_dt else None

        async with BinanceFuturesClient() as client:
            while True:
                raw_rates = await client.get_funding_rate(
                    symbol=symbol,
                    start_time=batch_start_ms,
                    end_time=end_ms,
                    limit=1000,
                )
                if not raw_rates:
                    break

                for r in raw_rates:
                    all_records.append(FundingRateRecord(
                        symbol=r.symbol,
                        funding_rate=float(r.funding_rate),
                        funding_time=datetime.fromtimestamp(
                            r.funding_time / 1000,
                            tz=__import__('datetime').timezone.utc,
                        ),
                    ))

                # If fewer than 1000 returned, we've reached the end
                if len(raw_rates) < 1000:
                    break

                # Advance to next page: last record time + 1ms
                batch_start_ms = raw_rates[-1].funding_time + 1

        console.print(f"[dim]Loaded {len(all_records)} funding rate records[/dim]")
        return all_records


    try:
        funding_records = asyncio.run(fetch_funding_rates())
        if not funding_records:
            console.print(f"[red]❌ No funding rate data available for {symbol}[/red]")
            raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]❌ Failed to fetch funding rates: {e}[/red]")
        console.print("[dim]Make sure you have network access to Binance API.[/dim]")
        raise typer.Exit(1)

    # Build engine config
    config = FundingArbEngineConfig(
        initial_capital=Decimal(str(capital)),
        position_size_pct=position_pct,
        max_positions=max_positions,
        entry_rate_threshold=entry_threshold,
        exit_rate_threshold=exit_threshold,
        max_hold_periods=max_hold,
        basis_spread_limit=basis_limit,
        lookback_periods=lookback,
        commission_rate=commission,
        start_date=start_dt,
        end_date=end_dt,
    )

    try:
        engine = FundingArbEngine(config, funding_records, verbose=verbose)
        metrics = engine.run(symbol)

        # Print rich summary
        engine.print_summary()

        # Key metrics panel
        net_color = "green" if metrics.total_net_pnl >= 0 else "red"
        console.print(Panel.fit(
            f"Funding Collected: [green]${metrics.total_funding_collected:,.2f}[/green]\n"
            f"Basis PnL:         [{'green' if metrics.total_basis_pnl >= 0 else 'red'}]"
            f"${metrics.total_basis_pnl:,.2f}[/{'green' if metrics.total_basis_pnl >= 0 else 'red'}]\n"
            f"Commission:        [red]-${abs(metrics.total_commission):,.2f}[/red]\n"
            f"Net PnL:           [{net_color}]${metrics.total_net_pnl:,.2f}[/{net_color}]\n"
            f"Total Return:      [{net_color}]{metrics.total_return_pct:+.2f}%[/{net_color}]\n"
            f"Max Drawdown:      [red]{metrics.max_drawdown_pct:.2f}%[/red]\n"
            f"Win Rate:          {metrics.win_rate*100:.1f}%  "
            f"({metrics.winning_trades}W / {metrics.losing_trades}L)\n"
            f"Avg Hold:          {metrics.avg_periods_held:.1f} periods "
            f"({metrics.avg_periods_held*8/24:.1f} days)\n"
            f"Final Capital:     ${float(metrics.final_capital):,.2f}",
            title="📊 Summary",
        ))


        if csv_report:
            out_path = Path(output_dir) if output_dir else None
            csv_file = engine.generate_report(out_path)
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")

        console.print("\n[green]✅ Funding Rate Arb Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# sol-amplitude command
# ---------------------------------------------------------------------------

@app.command("sol-amplitude")
def sol_amplitude_backtest(
    symbol: str = typer.Option("SOLUSDT", "-s", "--symbol", help="Trading pair (e.g. SOLUSDT)"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date YYYY-MM-DD (default: 2025-11-01)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date YYYY-MM-DD (default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", help="Initial capital (USD)"),
    cooling: int = typer.Option(24, "--cooling", help="Cooling period hours after trade"),
    consolidation: float = typer.Option(3.0, "--consolidation", help="Consolidation amplitude threshold (%%)"),
    weekly_lookback: int = typer.Option(7, "--weekly-lookback", help="Days to look back for weekly amplitude"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress per-candle output"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Export CSV trade report"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o", help="CSV output directory"),
) -> None:
    """SOL Amplitude Predictor backtest (weekly model).

    Uses previous 7-day amplitude to determine the current level, then waits
    for consolidation (threshold 2.2%, wider than ETH's 1.5%) + breakout.

    Example:

        duo backtest sol-amplitude --start 2025-11-01 --end 2026-02-18

        duo backtest sol-amplitude -s SOLUSDT --start 2025-01-01 --quiet --no-csv
    """
    from datetime import timezone as _tz
    from backend.backtest.amplitude_engine import AmplitudeEngine, AmplitudeEngineConfig
    from backend.strategies.eth_amplitude import ETHAmplitudeStrategy
    from backend.strategies.sol_amplitude import SOL_AMPLITUDE_LEVELS

    def _parse_date(s: Optional[str], default: datetime) -> datetime:
        if s is None:
            return default
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=_tz.utc)
        except ValueError:
            console.print(f"[red]Invalid date format: {s!r}. Use YYYY-MM-DD.[/red]")
            raise typer.Exit(1)

    start_dt = _parse_date(start, datetime(2025, 11, 1, tzinfo=_tz.utc))
    end_dt = _parse_date(end, datetime.now(tz=_tz.utc))

    console.print(Panel.fit(
        f"Symbol:          [cyan]{symbol.upper()}[/cyan]\n"
        f"Period:          {start_dt.date()} → {end_dt.date()}\n"
        f"Capital:         ${capital:,.2f}\n"
        f"Cooling:         {cooling}h\n"
        f"Consolidation:   {consolidation:.1f}%\n"
        f"Weekly lookback: {weekly_lookback}d",
        title="🔮 SOL Amplitude Predictor (Weekly Model)",
    ))

    config = AmplitudeEngineConfig(
        initial_capital=capital,
        cooling_period_hours=cooling,
        consolidation_threshold=consolidation,
        weekly_lookback_days=weekly_lookback,
        start_date=start_dt,
        end_date=end_dt,
    )

    strategy = ETHAmplitudeStrategy(
        amplitude_levels=SOL_AMPLITUDE_LEVELS,
        cooling_period_hours=cooling,
        consolidation_hours=4,
        consolidation_threshold=consolidation,
        weekly_lookback_days=weekly_lookback,
    )

    try:
        engine = AmplitudeEngine(config, strategy, model="weekly", verbose=not quiet)
        metrics = engine.run(symbol)
        engine.print_summary()

        if csv_report:
            out_path = Path(output_dir) if output_dir else Path("reports")
            csv_file = engine.generate_report(out_path, prefix="sol_amplitude")
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")

        console.print("\n[green]✅ SOL Amplitude Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# eth-amplitude command
# ---------------------------------------------------------------------------

@app.command("eth-amplitude")
def eth_amplitude_backtest(
    symbol: str = typer.Option("ETHUSDT", "-s", "--symbol", help="Trading pair (e.g. ETHUSDT)"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date YYYY-MM-DD (default: 2025-11-01)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date YYYY-MM-DD (default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", help="Initial capital (USD)"),
    cooling: int = typer.Option(20, "--cooling", help="Cooling period hours after trade"),
    consolidation: float = typer.Option(1.5, "--consolidation", help="Consolidation amplitude threshold (%%)"),
    weekly_lookback: int = typer.Option(7, "--weekly-lookback", help="Days to look back for weekly amplitude"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress per-candle output"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Export CSV trade report"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o", help="CSV output directory"),
) -> None:
    """ETH Amplitude Predictor backtest (weekly model).

    Uses previous 7-day amplitude to determine the current level, then waits
    for consolidation + breakout confirmation before entering a trade.

    Example:

        duo backtest eth-amplitude --start 2025-11-01 --end 2026-02-18

        duo backtest eth-amplitude -s ETHUSDT --start 2025-01-01 --quiet --no-csv
    """
    from datetime import timezone as _tz
    from backend.backtest.amplitude_engine import AmplitudeEngineConfig, make_eth_engine

    # Parse dates
    def _parse_date(s: Optional[str], default: datetime) -> datetime:
        if s is None:
            return default
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=_tz.utc)
        except ValueError:
            console.print(f"[red]Invalid date format: {s!r}. Use YYYY-MM-DD.[/red]")
            raise typer.Exit(1)

    start_dt = _parse_date(start, datetime(2025, 11, 1, tzinfo=_tz.utc))
    end_dt = _parse_date(end, datetime.now(tz=_tz.utc))

    console.print(Panel.fit(
        f"Symbol:          [cyan]{symbol.upper()}[/cyan]\n"
        f"Period:          {start_dt.date()} → {end_dt.date()}\n"
        f"Capital:         ${capital:,.2f}\n"
        f"Cooling:         {cooling}h\n"
        f"Consolidation:   {consolidation:.1f}%\n"
        f"Weekly lookback: {weekly_lookback}d",
        title="🔮 ETH Amplitude Predictor (Weekly Model)",
    ))

    config = AmplitudeEngineConfig(
        initial_capital=capital,
        cooling_period_hours=cooling,
        consolidation_threshold=consolidation,
        weekly_lookback_days=weekly_lookback,
        start_date=start_dt,
        end_date=end_dt,
    )

    try:
        engine = make_eth_engine(config, verbose=not quiet)
        metrics = engine.run(symbol)
        engine.print_summary()

        if csv_report:
            out_path = Path(output_dir) if output_dir else Path("reports")
            csv_file = engine.generate_report(out_path, prefix="eth_amplitude")
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")

        console.print("\n[green]✅ ETH Amplitude Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)
# ---------------------------------------------------------------------------
# amplitude command
# ---------------------------------------------------------------------------

@app.command("amplitude")
def amplitude_backtest(
    symbol: str = typer.Option("BTCUSDT", "-s", "--symbol", help="Trading pair (e.g. BTCUSDT)"),
    start: Optional[str] = typer.Option(None, "--start", help="Start date YYYY-MM-DD (default: 2025-11-01)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date YYYY-MM-DD (default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", help="Initial capital (USD)"),
    cooling: int = typer.Option(10, "--cooling", help="Cooling period hours after swing"),
    consolidation: float = typer.Option(1.3, "--consolidation", help="Consolidation amplitude threshold (%%)"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress per-candle output"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Export CSV trade report"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o", help="CSV output directory"),
) -> None:
    """BTC Amplitude Predictor backtest.

    Detects swing completions across 5 amplitude levels (micro/small/medium/large/huge),
    waits for consolidation, then enters on breakout confirmation.

    Example:

        duo backtest amplitude -s BTCUSDT --start 2025-01-01 --end 2026-02-15

        duo backtest amplitude --start 2025-11-01 --quiet --no-csv
    """
    from datetime import timezone as _tz
    from backend.backtest.amplitude_engine import AmplitudeEngineConfig, make_btc_engine

    # Parse dates
    def _parse_date(s: Optional[str], default: datetime) -> datetime:
        if s is None:
            return default
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=_tz.utc)
        except ValueError:
            console.print(f"[red]Invalid date format: {s!r}. Use YYYY-MM-DD.[/red]")
            raise typer.Exit(1)

    start_dt = _parse_date(start, datetime(2025, 11, 1, tzinfo=_tz.utc))
    end_dt = _parse_date(end, datetime.now(tz=_tz.utc))

    console.print(Panel.fit(
        f"Symbol:        [cyan]{symbol.upper()}[/cyan]\n"
        f"Period:        {start_dt.date()} → {end_dt.date()}\n"
        f"Capital:       ${capital:,.2f}\n"
        f"Cooling:       {cooling}h\n"
        f"Consolidation: {consolidation:.1f}%",
        title="🔮 BTC Amplitude Predictor",
    ))

    config = AmplitudeEngineConfig(
        initial_capital=capital,
        cooling_period_hours=cooling,
        consolidation_threshold=consolidation,
        start_date=start_dt,
        end_date=end_dt,
    )

    try:
        engine = make_btc_engine(config, verbose=not quiet)
        metrics = engine.run(symbol)
        engine.print_summary()

        if csv_report:
            out_path = Path(output_dir) if output_dir else Path("reports")
            csv_file = engine.generate_report(out_path, prefix="btc_amplitude")
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")

        console.print("\n[green]✅ Amplitude Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# amplitude-v2  — generic Engine V2 command (reads from coin_config.py)
# ---------------------------------------------------------------------------

@app.command("amplitude-v2")
def amplitude_v2_backtest(
    symbol: str = typer.Option("ETHUSDT", "-s", "--symbol",
                               help="Trading pair. See coin_config.py for supported symbols."),
    start: Optional[str] = typer.Option(None, "--start", help="Start date YYYY-MM-DD (default: 2025-11-01)"),
    end: Optional[str] = typer.Option(None, "--end", help="End date YYYY-MM-DD (default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", help="Initial capital (USD)"),
    cooling: Optional[int] = typer.Option(None, "--cooling",
                                          help="Cooling period hours (overrides coin_config default)"),
    consolidation: Optional[float] = typer.Option(None, "--consolidation",
                                                  help="Consolidation threshold %% (overrides coin_config default)"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress verbose output"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv", help="Export CSV trade report"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o", help="CSV output directory"),
) -> None:
    """Amplitude backtest — Engine V2, any symbol (reads defaults from coin_config.py).

    Supports any symbol registered in coin_config.py.
    Parameters default to coin_config values but can be overridden.

    Examples:

        duo backtest amplitude-v2 -s ETHUSDT --start 2025-11-01

        duo backtest amplitude-v2 -s BNBUSDT --start 2025-01-01 --quiet

        duo backtest amplitude-v2 -s SOLUSDT --cooling 20 --consolidation 2.5
    """
    from datetime import timezone as _tz
    from dataclasses import replace as dc_replace
    from backend.data.postgres import get_postgres_db
    from backend.backtest.engine_v2.coin_config import get_config, resolve_strategy, list_symbols
    from backend.backtest.engine_v2.data_feed import DataFeed
    from backend.backtest.engine_v2.execution import Execution
    from backend.backtest.engine_v2.account import Account
    from backend.backtest.engine_v2.runner import Runner

    def _parse_date(s: Optional[str], default: datetime) -> datetime:
        if s is None:
            return default
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=_tz.utc)
        except ValueError:
            console.print(f"[red]Invalid date format: {s!r}. Use YYYY-MM-DD.[/red]")
            raise typer.Exit(1)

    sym = symbol.upper()

    try:
        cfg = get_config(sym)
    except KeyError as e:
        console.print(f"[red]❌ {e}[/red]")
        console.print(f"[dim]Supported: {', '.join(list_symbols())}[/dim]")
        raise typer.Exit(1)

    # CLI params override coin_config defaults
    effective_cooling       = cooling        if cooling        is not None else cfg.cooling_period_hours
    effective_consolidation = consolidation  if consolidation  is not None else cfg.consolidation_threshold

    start_dt = _parse_date(start, datetime(2025, 11, 1, tzinfo=_tz.utc))
    end_dt   = _parse_date(end, datetime.now(tz=_tz.utc))

    console.print(Panel.fit(
        f"Symbol:        [cyan]{sym}[/cyan]\n"
        f"Period:        {start_dt.date()} → {end_dt.date()}\n"
        f"Capital:       ${capital:,.2f}\n"
        f"Cooling:       {effective_cooling}h\n"
        f"Consolidation: {effective_consolidation:.1f}%\n"
        f"Engine:        [yellow]V2 (modular)[/yellow]"
        + (f"\n[dim]{cfg.note}[/dim]" if cfg.note else ""),
        title=f"🔮 {sym} Amplitude Predictor V2",
    ))

    try:
        from datetime import date as _date
        from dataclasses import replace as dc_replace
        cfg_eff = dc_replace(cfg,
            cooling_period_hours=effective_cooling,
            consolidation_threshold=effective_consolidation,
        )

        # Freshness check
        if cfg.last_optimized:
            try:
                days_since = (_date.today() - _date.fromisoformat(cfg.last_optimized)).days
                if days_since > 60:
                    console.print(f"[yellow]⚠️  {sym} 参数已 {days_since} 天未重优化（上次: {cfg.last_optimized}）[/yellow]")
                    console.print(f"[dim]   建议运行: duo backtest amplitude-wf -s {sym}[/dim]")
            except ValueError:
                pass

        strategy = resolve_strategy(cfg_eff)

        db = get_postgres_db()
        db.connect()
        feed = DataFeed(db)
        runner = Runner(
            feed=feed,
            strategy=strategy,
            execution=Execution(feed, strategy, sym),
            account=Account(
                capital, strategy,
                commission_rate=cfg.commission_rate,
                slippage_pct=cfg.slippage_pct,
            ),
            verbose=not quiet,
            cooling_period_hours=effective_cooling,
            consolidation_threshold=effective_consolidation,
            weekly_lookback_days=cfg_eff.weekly_lookback_days,  # ← was missing: caused wrong level determination
        )
        result = runner.run(sym, start_dt, end_dt, model=cfg.model)

        # ── Rich summary ──────────────────────────────────────────────
        inf_s = lambda v: "∞" if v >= 99 else f"{v:.2f}"
        console.print(f"\n  Signals : {result.total_signals}  (conv {result.signal_conversion_pct:.0f}%)")
        console.print(f"  Active  : {result.active_trades}  (W:{result.winning_trades} L:{result.losing_trades} WR:{result.win_rate*100:.1f}%)")
        console.print(f"  Long/Short: {result.long_trades}L / {result.short_trades}S  (L-WR:{result.long_win_rate:.0f}% / S-WR:{result.short_win_rate:.0f}%)")
        ret_color = "green" if result.total_return_pct >= 0 else "red"
        console.print(f"  Capital : ${result.final_capital:,.2f}  [{ret_color}]({result.total_return_pct:+.2f}%)[/{ret_color}]")
        console.print(f"  Fees    : -${result.total_fees_pct/100*capital:.2f}  (-{result.total_fees_pct:.2f}% of capital)")
        console.print(f"  [dim]── Risk ──────────────────────────────────────────[/dim]")
        console.print(f"  PF      : {inf_s(result.profit_factor)}     R:R  : {inf_s(result.rr_ratio)}")
        console.print(f"  EV      : {result.expectancy_pct:+.2f}%/trade   Sharpe: {result.sharpe_ratio:.3f}")
        console.print(f"  MaxCL   : {result.max_consecutive_losses}         AvgHold: {result.avg_holding_hours:.0f}h")
        if result.level_stats:
            console.print(f"  [dim]── Level Breakdown ──────────────────────────────[/dim]")
            for lv_name, st in sorted(result.level_stats.items()):
                console.print(f"  {lv_name:<8}: {st['trades']:>3} trades  WR={st['wr']:.0f}%  AvgRet={st['avg_ret_pct']:+.1f}%")

        if csv_report and result.total_signals > 0:
            out_path = Path(output_dir) if output_dir else Path("reports")
            prefix = sym.lower().replace("usdt", "") + "_amplitude_v2"
            csv_file = runner.export_csv(result, output_dir=out_path, prefix=prefix)
            console.print(f"\n[dim]CSV report: {csv_file}[/dim]")

        # Equity curve
        if result.equity_curve:
            from backend.backtest.engine_v2.visualization import print_equity_curve
            print_equity_curve(
                equity_curve=result.equity_curve,
                initial_capital=result.initial_capital,
                symbol=sym,
            )

        db.close()
        console.print(f"\n[green]✅ {sym} Amplitude V2 Backtest completed![/green]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


# Convenience aliases kept for backward compatibility
@app.command("btc-amplitude-v2", hidden=True)
def btc_amplitude_v2_alias(
    start: Optional[str] = typer.Option(None, "--start"),
    end: Optional[str] = typer.Option(None, "--end"),
    capital: float = typer.Option(10_000.0, "--capital"),
    cooling: Optional[int] = typer.Option(None, "--cooling"),
    consolidation: Optional[float] = typer.Option(None, "--consolidation"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o"),
) -> None:
    """Alias for: duo backtest amplitude-v2 -s BTCUSDT (use amplitude-v2 instead)."""
    import sys
    sys.argv = [sys.argv[0], "amplitude-v2", "-s", "BTCUSDT"] + sys.argv[2:]
    amplitude_v2_backtest(symbol="BTCUSDT", start=start, end=end, capital=capital,
                          cooling=cooling, consolidation=consolidation,
                          quiet=quiet, csv_report=csv_report, output_dir=output_dir)


@app.command("eth-amplitude-v2", hidden=True)
def eth_amplitude_v2_alias(
    start: Optional[str] = typer.Option(None, "--start"),
    end: Optional[str] = typer.Option(None, "--end"),
    capital: float = typer.Option(10_000.0, "--capital"),
    cooling: Optional[int] = typer.Option(None, "--cooling"),
    consolidation: Optional[float] = typer.Option(None, "--consolidation"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o"),
) -> None:
    """Alias for: duo backtest amplitude-v2 -s ETHUSDT (use amplitude-v2 instead)."""
    amplitude_v2_backtest(symbol="ETHUSDT", start=start, end=end, capital=capital,
                          cooling=cooling, consolidation=consolidation,
                          quiet=quiet, csv_report=csv_report, output_dir=output_dir)


@app.command("sol-amplitude-v2", hidden=True)
def sol_amplitude_v2_alias(
    start: Optional[str] = typer.Option(None, "--start"),
    end: Optional[str] = typer.Option(None, "--end"),
    capital: float = typer.Option(10_000.0, "--capital"),
    cooling: Optional[int] = typer.Option(None, "--cooling"),
    consolidation: Optional[float] = typer.Option(None, "--consolidation"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o"),
) -> None:
    """Alias for: duo backtest amplitude-v2 -s SOLUSDT (use amplitude-v2 instead)."""
    amplitude_v2_backtest(symbol="SOLUSDT", start=start, end=end, capital=capital,
                          cooling=cooling, consolidation=consolidation,
                          quiet=quiet, csv_report=csv_report, output_dir=output_dir)


@app.command("amplitude-wf")
def amplitude_wf_backtest(
    symbol: str = typer.Option("ETHUSDT", "--symbol", "-s", help="Trading pair"),
    train_start: str = typer.Option("2025-01-01", "--train-start", help="Train period start YYYY-MM-DD"),
    train_end: str = typer.Option("2025-09-30", "--train-end", help="Train period end YYYY-MM-DD"),
    test_start: str = typer.Option("2025-10-01", "--test-start", help="Test period start YYYY-MM-DD"),
    test_end: Optional[str] = typer.Option(None, "--test-end", help="Test period end (default: today)"),
    top_n: int = typer.Option(5, "--top-n", help="Number of top train combos to validate on test period"),
    capital: float = typer.Option(10_000.0, "--capital", help="Initial capital per run (USD)"),
    model: Optional[str] = typer.Option(None, "--model", help="Override model (weekly/btc)"),
    strategy_name: Optional[str] = typer.Option(None, "--strategy", help="Override strategy (eth/sol/btc)"),
) -> None:
    """Run a full walk-forward optimization: train → validate → recommend.

    Example:
        duo backtest amplitude-wf -s ETHUSDT
        duo backtest amplitude-wf -s BTCUSDT --model weekly --strategy eth
    """
    from backend.backtest.engine_v2.walk_forward import run_walk_forward
    from backend.backtest.engine_v2.coin_config import get_config
    import dataclasses

    sym = symbol.upper()
    cfg = get_config(sym)

    if model or strategy_name:
        kwargs: dict = {}
        if model:
            kwargs["model"] = model
        if strategy_name:
            kwargs["strategy"] = strategy_name
        cfg = dataclasses.replace(cfg, **kwargs)

    try:
        run_walk_forward(
            symbol=sym,
            train_start=train_start,
            train_end=train_end,
            test_start=test_start,
            test_end=test_end,
            top_n=top_n,
            cfg_override=cfg,
            initial_capital=capital,
        )
    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


@app.command("amplitude-portfolio")
def amplitude_portfolio_backtest(
    symbols: str = typer.Option(
        "ETHUSDT,SOLUSDT,BTCUSDT",
        "--symbols", "-s",
        help="Comma-separated list of symbols, e.g. ETHUSDT,SOLUSDT,BTCUSDT",
    ),
    start: str = typer.Option("2025-01-01", "--start", help="Start date YYYY-MM-DD"),
    end: Optional[str] = typer.Option(None, "--end", help="End date YYYY-MM-DD (default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", help="Total portfolio capital (USD)"),
    max_positions: int = typer.Option(5, "--max-positions", "-n",
                                      help="Max concurrent open positions"),
    per_position_pct: float = typer.Option(0.20, "--per-position-pct", "-p",
                                           help="Capital % per position (e.g. 0.20 = 20%)"),
    chart: bool = typer.Option(True, "--chart/--no-chart",
                               help="Show ASCII equity curve after run"),
    csv_report: bool = typer.Option(True, "--csv/--no-csv",
                                   help="Export trades CSV to reports/"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o",
                                             help="Directory for CSV output (default: reports/)"),
    reinvest: bool = typer.Option(False, "--reinvest/--no-reinvest",
                                  help="Compound profits into next trades (default: OFF = fixed sizing)"),
    adaptive: bool = typer.Option(False, "--adaptive/--no-adaptive",
                                  help="Adaptive sizing: min(running, initial)×pct — scales down on loss, no compounding on gain"),
    max_per_symbol: int = typer.Option(1, "--max-per-symbol",
                                       help="Max concurrent open positions per symbol (default 1 = no stacking)"),
    per_position_usd: Optional[float] = typer.Option(None, "--per-position-usd",
                                                     help="Fixed dollar amount per position (overrides --per-position-pct)"),
    strategy_sizing: bool = typer.Option(False, "--strategy-sizing/--fixed-sizing",
                                         help="Use strategy's per-level invest_ratio (matches single-symbol backtest) vs fixed pct sizing"),
    max_hold_hours: int = typer.Option(0, "--max-hold-hours",
                                       help="Max holding hours before forced market-price close (0 = no limit)"),
) -> None:
    """Multi-symbol shared capital pool portfolio backtest.

    Simulates running multiple coins simultaneously with a single shared
    capital pool. Positions that can't enter (slots full or insufficient
    capital) are tracked as skipped trades.

    Example:
        duo backtest amplitude-portfolio -s ETHUSDT,SOLUSDT,BTCUSDT --capital 30000 -n 3
        duo backtest amplitude-portfolio -s ETHUSDT,SOLUSDT --start 2025-06-01 -p 0.25
    """
    from backend.backtest.engine_v2.portfolio_backtest import PortfolioRunner

    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not sym_list:
        console.print("[red]❌ No symbols provided.[/red]")
        raise typer.Exit(1)

    console.print(f"\n[bold cyan]📊 Portfolio Backtest[/bold cyan]")
    console.print(f"  Symbols  : {', '.join(sym_list)}")
    sizing_label = "strategy per-level" if strategy_sizing else "fixed pct"
    if per_position_usd is not None:
        console.print(f"  Capital  : ${capital:,.2f}  MaxPos={max_positions}  "
                      f"PerPos=${per_position_usd:,.0f}/仓 (fixed USD)")
    elif strategy_sizing:
        console.print(f"  Capital  : ${capital:,.2f}  MaxPos={max_positions}  "
                      f"Sizing=策略级别 (per-level invest_ratio)")
    else:
        console.print(f"  Capital  : ${capital:,.2f}  MaxPos={max_positions}  "
                      f"PerPos={per_position_pct*100:.0f}%")
    if max_hold_hours > 0:
        console.print(f"  超时平仓 : {max_hold_hours}h ({max_hold_hours/24:.0f}天)")

    try:
        runner = PortfolioRunner()
        result = runner.run(
            symbols=sym_list,
            start=start,
            end=end,
            initial_capital=capital,
            max_positions=max_positions,
            per_position_pct=per_position_pct,
            per_position_usd=per_position_usd,
            reinvest=reinvest,
            adaptive=adaptive,
            max_per_symbol=max_per_symbol,
            verbose=True,
            use_strategy_sizing=strategy_sizing,
            max_holding_hours=max_hold_hours,
        )

        # Optional equity curve
        if chart and result.equity_curve:
            from backend.backtest.engine_v2.visualization import print_equity_curve
            print_equity_curve(
                equity_curve=result.equity_curve,
                initial_capital=result.initial_capital,
                symbol=f"Portfolio ({', '.join(sym_list)})",
            )

        # CSV export
        if csv_report and result.total_active > 0:
            out_path = output_dir or "reports"
            csv_file = result.export_csv(output_dir=out_path, prefix="portfolio")
            console.print(f"\n[dim]📁 CSV report: {csv_file}[/dim]")

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


@app.command("amplitude-portfolio-opt")
def amplitude_portfolio_opt(
    symbols: str = typer.Option(..., "--symbols", "-s",
                                help="Comma-separated symbols, e.g. ETHUSDT,SOLUSDT,BTCUSDT"),
    start: str = typer.Option("2022-01-01", "--start",
                              help="Start date (YYYY-MM-DD)"),
    end: Optional[str] = typer.Option(None, "--end",
                                      help="End date (YYYY-MM-DD, default: today)"),
    capital: float = typer.Option(10_000.0, "--capital", "-c",
                                  help="Initial capital"),
    max_pos_min: int = typer.Option(2, "--max-pos-min", help="Min max_positions in grid"),
    max_pos_max: int = typer.Option(6, "--max-pos-max", help="Max max_positions in grid"),
    pct_min: float = typer.Option(0.10, "--pct-min", help="Min per_position_pct in grid"),
    pct_max: float = typer.Option(0.30, "--pct-max", help="Max per_position_pct in grid"),
    pct_step: float = typer.Option(0.05, "--pct-step", help="per_position_pct grid step"),
    sizing_modes: str = typer.Option("fixed,adaptive", "--sizing-modes",
                                     help="Comma-separated: fixed,adaptive,compound"),
    sort_by: str = typer.Option("sharpe", "--sort-by",
                                help="Sort metric: sharpe | total_return | max_dd"),
    top_n: int = typer.Option(10, "--top-n", help="Show top N results in final table"),
) -> None:
    """Grid-search over portfolio-level parameters (max_positions × per_position_pct × sizing_mode).

    Phase 1 (individual symbol backtests) runs ONCE, then Phase 2 (capital pool replay)
    is repeated for every grid combination — very fast even with large grids.

    Examples::

        # Default grid: maxPos 2-6, pct 10-30%, fixed+adaptive
        duo backtest amplitude-portfolio-opt -s ETHUSDT,SOLUSDT,BTCUSDT --capital 10000

        # Sort by max drawdown (risk-first)
        duo backtest amplitude-portfolio-opt \\
            -s ETHUSDT,SOLUSDT,BTCUSDT,BNBUSDT,XRPUSDT \\
            --sort-by max_dd --top-n 15

        # Narrow grid, add compound mode
        duo backtest amplitude-portfolio-opt \\
            -s ETHUSDT,XRPUSDT \\
            --max-pos-min 3 --max-pos-max 5 \\
            --pct-min 0.15 --pct-max 0.25 \\
            --sizing-modes fixed,adaptive,compound
    """
    from backend.backtest.engine_v2.portfolio_backtest import PortfolioOptimizer

    sym_list   = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    modes_list = [m.strip() for m in sizing_modes.split(",") if m.strip()]

    # Build grids
    max_pos_grid = list(range(max_pos_min, max_pos_max + 1))
    pct_grid: list[float] = []
    v = pct_min
    while v <= pct_max + 1e-9:
        pct_grid.append(round(v, 4))
        v += pct_step

    try:
        opt = PortfolioOptimizer()
        results = opt.optimize(
            symbols=sym_list,
            start=start,
            end=end,
            initial_capital=capital,
            max_positions_grid=max_pos_grid,
            per_position_pct_grid=pct_grid,
            sizing_modes=modes_list,
            sort_by=sort_by,
            verbose=True,
        )

        if results:
            best = results[0]
            console.print(
                f"\n[bold green]★ Best: maxPos={best.max_positions}  "
                f"pct={best.per_position_pct*100:.0f}%  mode={best.sizing_mode}  "
                f"→ ret={best.total_return_pct:+.1f}%  sharpe={best.sharpe:.3f}  "
                f"dd=-{best.max_dd_pct:.1f}%[/bold green]"
            )

    except Exception as e:
        console.print(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# Helper: patch coin_config.py in-place for a single symbol
# ---------------------------------------------------------------------------

def _patch_coin_config(symbol: str, cooling_h: int, consol_pct: float,
                        train_ret: float, train_wr: float,
                        test_ret: float, test_wr: float,
                        combo_score: float, today: str) -> bool:
    """Update cooling_period_hours, consolidation_threshold, note, last_optimized
    for *symbol* in coin_config.py in-place.

    Works with both single-line and multi-line CoinConfig entries.
    Returns True on success, False if symbol not found.
    """
    import re
    from pathlib import Path

    cfg_path = Path(__file__).parent.parent.parent / "backtest" / "engine_v2" / "coin_config.py"
    lines = cfg_path.read_text(encoding="utf-8").splitlines(keepends=True)

    sym_pat = re.compile(rf'^\s*"{re.escape(symbol)}"\s*:')
    note_str = (
        f'Full-cycle WF: cooling={cooling_h}h consol={consol_pct}% '
        f'(train{train_ret:+.0f}% WR={train_wr:.0f}%, '
        f'test{test_ret:+.0f}% WR={test_wr:.0f}%, score={combo_score:.1f})'
    )

    # Find the start line of this symbol's block
    start_i = next((i for i, l in enumerate(lines) if sym_pat.match(l)), None)
    if start_i is None:
        return False

    # Find the end line: first line at or after start_i that matches `),`
    end_i = start_i
    for i in range(start_i, min(start_i + 20, len(lines))):
        if re.search(r'\)\s*,?\s*$', lines[i].rstrip('\n')) and i > start_i:
            end_i = i
            break
        # single-line case: the whole entry is on start_i, ends with ),
        if i == start_i and re.search(r'\)\s*,\s*$', lines[i].rstrip('\n')):
            end_i = i
            break

    # Collect the block lines
    block = lines[start_i: end_i + 1]
    block_text = "".join(block)

    # Apply replacements on block_text
    block_text = re.sub(
        r'(cooling_period_hours\s*=\s*)\d+',
        lambda m: m.group(1) + str(cooling_h),
        block_text, count=1,
    )
    block_text = re.sub(
        r'(consolidation_threshold\s*=\s*)[\d.]+',
        lambda m: m.group(1) + str(consol_pct),
        block_text, count=1,
    )
    block_text = re.sub(
        r'(note\s*=\s*)"[^"]*"',
        lambda m: m.group(1) + f'"{note_str}"',
        block_text, count=1,
    )

    if re.search(r'last_optimized\s*=', block_text):
        block_text = re.sub(
            r'(last_optimized\s*=\s*)"[^"]*"',
            lambda m: m.group(1) + f'"{today}"',
            block_text, count=1,
        )
    else:
        # Append last_optimized on the note= line itself
        block_text = re.sub(
            r'(note\s*=\s*"[^"]*")(,?)(\s*[\n)])',
            lambda m: m.group(1) + f', last_optimized="{today}"' + m.group(2) + m.group(3),
            block_text, count=1,
        )

    new_lines = block_text.splitlines(keepends=True)
    lines[start_i: end_i + 1] = new_lines
    cfg_path.write_text("".join(lines), encoding="utf-8")
    return True


@app.command("amplitude-wf-batch")
def amplitude_wf_batch(
    train_start: str = typer.Option("2022-01-01", "--train-start",
                                    help="Training period start (default: 2022-01-01)"),
    train_end: str = typer.Option("2024-12-31", "--train-end",
                                  help="Training period end (default: 2024-12-31)"),
    test_start: str = typer.Option("2025-01-01", "--test-start",
                                   help="Test period start (default: 2025-01-01)"),
    symbols: Optional[str] = typer.Option(None, "--symbols", "-s",
                                          help="Comma-separated subset of symbols (default: all pending)"),
    workers: int = typer.Option(4, "--workers", "-w",
                                help="Parallel worker threads (default: 4)"),
    force: bool = typer.Option(False, "--force",
                               help="Re-run even for already-optimized symbols"),
    top_n: int = typer.Option(5, "--top-n", help="Top-N combos to validate on test period"),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Print which symbols would be processed, without running"),
) -> None:
    """Batch walk-forward optimization for all (or pending) coins in coin_config.py.

    Runs WF for each symbol in a thread pool, then automatically patches
    coin_config.py with the best cooling_period_hours and consolidation_threshold.

    Examples::

        # Optimize all 41 pending symbols (4 parallel workers, ~35 min)
        duo backtest amplitude-wf-batch

        # Only specific symbols, 6 workers
        duo backtest amplitude-wf-batch -s ETHUSDT,XRPUSDT,BNBUSDT -w 6

        # Force re-run everything
        duo backtest amplitude-wf-batch --force

        # Dry run: see which symbols would be processed
        duo backtest amplitude-wf-batch --dry-run
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from datetime import date

    from backend.backtest.engine_v2.coin_config import COIN_CONFIGS
    from backend.backtest.engine_v2.walk_forward import run_walk_forward

    today = date.today().isoformat()

    # Determine symbols to process
    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        sym_list = sorted(COIN_CONFIGS.keys())

    if not force:
        sym_list = [
            s for s in sym_list
            if getattr(COIN_CONFIGS[s], "last_optimized", None) != today
        ]

    if not sym_list:
        console.print("[green]✅ All symbols already optimized today. Use --force to re-run.[/green]")
        return

    console.print(f"\n[bold cyan]🔄 Amplitude WF Batch[/bold cyan]")
    console.print(f"  Symbols  : {len(sym_list)} coins")
    console.print(f"  Train    : {train_start} → {train_end}")
    console.print(f"  Test     : {test_start} → today")
    console.print(f"  Workers  : {workers}")
    console.print(f"  Auto patch coin_config.py: ✅\n")

    if dry_run:
        console.print("[bold]Dry run — symbols that would be processed:[/bold]")
        for s in sym_list:
            console.print(f"  {s}")
        return

    # Thread-safe results accumulator
    results_lock = threading.Lock()
    results: list[dict] = []
    errors:  list[dict] = []

    def _run_one(sym: str) -> dict | None:
        try:
            wf = run_walk_forward(
                symbol=sym,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                top_n=top_n,
                verbose_runs=False,
            )
            if wf.best is None:
                return {"symbol": sym, "status": "no_result"}

            best = wf.best
            patched = _patch_coin_config(
                symbol=sym,
                cooling_h=best.cooling_h,
                consol_pct=best.consolidation_pct,
                train_ret=best.train_ret,
                train_wr=best.train_wr * 100,
                test_ret=best.test_ret,
                test_wr=best.test_wr * 100,
                combo_score=best.combo_score,
                today=today,
            )
            return {
                "symbol": sym,
                "status": "ok" if patched else "patch_failed",
                "cooling_h": best.cooling_h,
                "consol_pct": best.consolidation_pct,
                "train_ret": best.train_ret,
                "train_wr": best.train_wr * 100,
                "test_ret": best.test_ret,
                "test_wr": best.test_wr * 100,
                "combo_score": best.combo_score,
                "elapsed":  wf.elapsed_s,
            }
        except Exception as exc:
            return {"symbol": sym, "status": "error", "error": str(exc)}

    # Run with thread pool
    done_count = 0
    total = len(sym_list)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_one, sym): sym for sym in sym_list}
        for future in as_completed(futures):
            sym = futures[future]
            res = future.result()
            done_count += 1
            with results_lock:
                if res and res["status"] == "ok":
                    results.append(res)
                    console.print(
                        f"  [{done_count:>3}/{total}] [green]✅[/green] {sym:<14} "
                        f"cooling={res['cooling_h']}h  consol={res['consol_pct']}%  "
                        f"test{res['test_ret']:+.1f}%  WR={res['test_wr']:.0f}%  "
                        f"({res['elapsed']:.0f}s)"
                    )
                else:
                    errors.append(res or {"symbol": sym, "status": "unknown"})
                    console.print(
                        f"  [{done_count:>3}/{total}] [red]❌[/red] {sym:<14} "
                        f"— {(res or {}).get('error', res.get('status', '?') if res else '?')}"
                    )

    # Summary table
    console.print(f"\n{'='*70}")
    console.print(f"  [bold]📊 Batch WF Summary — {len(results)}/{total} succeeded[/bold]")
    console.print(f"{'='*70}")

    # Sort by test_ret descending
    results.sort(key=lambda x: x["test_ret"], reverse=True)
    positive = [r for r in results if r["test_ret"] >= 0]
    negative = [r for r in results if r["test_ret"] < 0]

    console.print(f"\n  [green]✅ Positive test return ({len(positive)} coins):[/green]")
    for r in positive:
        console.print(
            f"    {r['symbol']:<14} cooling={r['cooling_h']}h  consol={r['consol_pct']}%  "
            f"test[green]{r['test_ret']:+.1f}%[/green]  WR={r['test_wr']:.0f}%"
        )

    if negative:
        console.print(f"\n  [yellow]⚠️  Negative test return ({len(negative)} coins — keep but caution):[/yellow]")
        for r in negative:
            console.print(
                f"    {r['symbol']:<14} cooling={r['cooling_h']}h  consol={r['consol_pct']}%  "
                f"test[red]{r['test_ret']:+.1f}%[/red]  WR={r['test_wr']:.0f}%"
            )

    if errors:
        console.print(f"\n  [red]❌ Errors ({len(errors)} coins):[/red]")
        for e in errors:
            console.print(f"    {e['symbol']:<14} — {e.get('error', e.get('status'))}")

    console.print(f"\n  [dim]coin_config.py auto-patched for {len(results)} symbols[/dim]")
    console.print(f"{'='*70}\n")


# ---------------------------------------------------------------------------
# Correlation Analysis helpers
# ---------------------------------------------------------------------------

def _build_daily_returns(equity_curve: list, start_dt, end_dt) -> dict:
    """Convert equity curve list[(datetime, float)] → daily return dict {date: pct}."""
    import numpy as np
    from datetime import timedelta

    if not equity_curve:
        return {}
    curve = sorted(equity_curve, key=lambda x: x[0])
    daily_eq: dict = {}
    for dt, eq in curve:
        daily_eq[dt.date()] = eq

    start_date, end_date = start_dt.date(), end_dt.date()
    all_dates, cur = [], start_date
    while cur <= end_date:
        all_dates.append(cur)
        cur += timedelta(days=1)
    if not all_dates:
        return {}

    prev_eq = curve[0][1]
    filled = []
    for d in all_dates:
        if d in daily_eq:
            prev_eq = daily_eq[d]
        filled.append(prev_eq)
    if len(filled) < 2:
        return {}

    arr = np.array(filled, dtype=float)
    pct = np.where(arr[:-1] != 0, (arr[1:] - arr[:-1]) / arr[:-1], 0.0)
    return {all_dates[i + 1]: float(pct[i]) for i in range(len(pct))}


def _pearson_corr(a: list, b: list) -> float:
    import numpy as np
    if len(a) < 2:
        return 0.0
    arr_a, arr_b = np.array(a, dtype=float), np.array(b, dtype=float)
    if arr_a.std() == 0 or arr_b.std() == 0:
        return 0.0
    return float(np.corrcoef(arr_a, arr_b)[0, 1])


def _corr_color(c: float) -> str:
    abs_c = abs(c)
    if abs_c < 0.3:
        return "green"
    elif abs_c < 0.6:
        return "yellow"
    return "red"


@app.command("amplitude-corr-analysis")
def amplitude_corr_analysis(
    start: str = typer.Option("2025-01-01", "--start", help="Backtest start date"),
    end: Optional[str] = typer.Option(None, "--end", help="Backtest end date (default: today)"),
    symbols: Optional[str] = typer.Option(
        None, "--symbols", "-s",
        help="Comma-separated symbols (default: 19 positive WF coins)",
    ),
    workers: int = typer.Option(4, "--workers", "-w", help="Parallel threads"),
    threshold: float = typer.Option(
        0.5, "--threshold", help="Max abs-correlation to include in subset"
    ),
    max_subset: int = typer.Option(12, "--max-subset", help="Max coins in subset"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="CSV output path"),
) -> None:
    """Pairwise correlation analysis for amplitude coins.

    Runs backtests, computes daily-return Pearson correlations, then
    applies greedy subset selection to find a low-correlation portfolio.

    Examples::

        duo backtest amplitude-corr-analysis
        duo backtest amplitude-corr-analysis --symbols ETHUSDT,BNBUSDT,LINKUSDT
        duo backtest amplitude-corr-analysis --threshold 0.4 --max-subset 8 --output reports/corr.csv
    """
    import time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from datetime import datetime, timezone

    from backend.data.postgres import get_postgres_db
    from backend.backtest.engine_v2.coin_config import COIN_CONFIGS, get_config, resolve_strategy
    from backend.backtest.engine_v2.data_feed import DataFeed
    from backend.backtest.engine_v2.execution import Execution
    from backend.backtest.engine_v2.account import Account
    from backend.backtest.engine_v2.runner import Runner

    DEFAULT_POSITIVE_COINS = [
        "ETHUSDT", "BNBUSDT", "ENAUSDT", "AAVEUSDT", "LINKUSDT",
        "KASUSDT", "TRXUSDT", "XLMUSDT", "ETCUSDT", "SUIUSDT",
        "FILUSDT", "TRUMPUSDT", "POLUSDT", "JUPUSDT", "EGLDUSDT",
        "UNIUSDT", "AVAXUSDT", "SEIUSDT", "DOGEUSDT",
    ]

    sym_list: list
    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        sym_list = [s for s in DEFAULT_POSITIVE_COINS if s in COIN_CONFIGS]

    start_dt = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    end_dt = (
        datetime.fromisoformat(end).replace(tzinfo=timezone.utc)
        if end else datetime.now(tz=timezone.utc)
    )

    console.print(f"\n{'='*65}")
    console.print(f"  [bold cyan]📊 Amplitude Correlation Analysis[/bold cyan]")
    console.print(f"  Coins     : {len(sym_list)}")
    console.print(f"  Period    : {start_dt.date()} → {end_dt.date()}")
    console.print(f"  Threshold : ≤{threshold}")
    console.print(f"{'='*65}\n")

    def _run_one(sym: str) -> dict:
        t0 = time.time()
        try:
            cfg = get_config(sym)
            strategy = resolve_strategy(cfg)
            db = get_postgres_db()
            db.connect()
            feed = DataFeed(db)
            execution = Execution(feed, strategy, sym)
            account = Account(10_000.0, strategy,
                              commission_rate=cfg.commission_rate,
                              slippage_pct=cfg.slippage_pct)
            runner = Runner(
                feed=feed, strategy=strategy, execution=execution,
                account=account, verbose=False,
                cooling_period_hours=cfg.cooling_period_hours,
                consolidation_threshold=cfg.consolidation_threshold,
            )
            result = runner.run(sym, start_dt, end_dt, model=cfg.model)
            db.close()
            init_cap = getattr(result, "initial_capital", 10_000.0)
            final_cap = getattr(result, "final_capital", init_cap)
            total_ret = (final_cap - init_cap) / init_cap * 100 if init_cap > 0 else 0.0
            daily = _build_daily_returns(result.equity_curve, start_dt, end_dt)
            return {
                "symbol": sym, "status": "ok",
                "daily_returns": daily,
                "total_ret": total_ret,
                "active_trades": getattr(result, "active_trades", 0),
                "elapsed": time.time() - t0,
            }
        except Exception as exc:
            return {"symbol": sym, "status": "error", "error": str(exc),
                    "elapsed": time.time() - t0}

    coin_data: dict = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_one, sym): sym for sym in sym_list}
        for fut in as_completed(futures):
            sym = futures[fut]
            res = fut.result()
            coin_data[sym] = res
            if res["status"] == "ok":
                console.print(
                    f"  ✅ {sym:<14} ret{res['total_ret']:+.1f}%  "
                    f"({res['elapsed']:.1f}s)"
                )
            else:
                console.print(f"  ❌ {sym:<14} {res.get('error', '?')}")

    ok_syms = [s for s in sym_list if coin_data.get(s, {}).get("status") == "ok"]
    if len(ok_syms) < 2:
        console.print("[red]Need at least 2 successful backtests.[/red]")
        return

    # Build aligned daily return arrays
    all_dates = sorted(set(d for sym in ok_syms for d in coin_data[sym]["daily_returns"]))
    ret_arrays: dict = {}
    for sym in ok_syms:
        dr = coin_data[sym]["daily_returns"]
        ret_arrays[sym] = [dr.get(d, 0.0) for d in all_dates]

    # Compute correlation matrix
    corr: dict = {}
    n = len(ok_syms)
    for i in range(n):
        for j in range(n):
            si, sj = ok_syms[i], ok_syms[j]
            if i == j:
                corr[(si, sj)] = 1.0
            elif (sj, si) in corr:
                corr[(si, sj)] = corr[(sj, si)]
            else:
                corr[(si, sj)] = _pearson_corr(ret_arrays[si], ret_arrays[sj])

    # Print correlation matrix
    console.print(f"\n  [bold]Pairwise Correlation Matrix[/bold]\n")
    headers = [s.replace("USDT", "")[:6] for s in ok_syms]
    tbl = Table(show_header=True, header_style="bold white", box=None, padding=(0, 1))
    tbl.add_column("", style="bold", width=7)
    for h in headers:
        tbl.add_column(h, justify="right", width=6)

    for i, si in enumerate(ok_syms):
        row = [si.replace("USDT", "")[:6]]
        for j, sj in enumerate(ok_syms):
            c = corr[(si, sj)]
            if i == j:
                row.append("[dim]1.00[/dim]")
            else:
                color = _corr_color(c)
                row.append(f"[{color}]{c:+.2f}[/{color}]")
        tbl.add_row(*row)
    console.print(tbl)

    # Greedy subset selection (sort by return desc, pick if max |corr| ≤ threshold)
    ranked = sorted(ok_syms, key=lambda s: coin_data[s]["total_ret"], reverse=True)
    selected: list = []
    rejected: list = []
    for sym in ranked:
        if len(selected) >= max_subset:
            break
        if not selected:
            selected.append(sym)
            continue
        max_c = max(abs(corr[(sym, s)]) for s in selected)
        if max_c <= threshold:
            selected.append(sym)
        else:
            worst = max(selected, key=lambda s: abs(corr[(sym, s)]))
            rejected.append((sym, worst, corr[(sym, worst)]))

    console.print(
        f"\n  [bold green]✅ Recommended Subset[/bold green]  "
        f"(threshold≤{threshold}, max={max_subset})\n"
    )
    sel_tbl = Table(show_header=True, header_style="bold white", box=None, padding=(0, 1))
    sel_tbl.add_column("#", width=3)
    sel_tbl.add_column("Symbol", width=14)
    sel_tbl.add_column("Test Return", justify="right", width=12)
    sel_tbl.add_column("Trades", justify="right", width=8)
    sel_tbl.add_column("Max |corr| in portfolio", justify="right", width=24)
    for idx, sym in enumerate(selected, 1):
        ret = coin_data[sym]["total_ret"]
        trades = coin_data[sym]["active_trades"]
        others = [s for s in selected if s != sym]
        max_c = max((abs(corr[(sym, s)]) for s in others), default=0.0)
        rc = "green" if ret >= 0 else "red"
        sel_tbl.add_row(
            str(idx), sym,
            f"[{rc}]{ret:+.1f}%[/{rc}]",
            str(trades),
            f"[{_corr_color(max_c)}]{max_c:.2f}[/{_corr_color(max_c)}]",
        )
    console.print(sel_tbl)

    if rejected:
        console.print(f"\n  [yellow]Excluded (high |corr|):[/yellow]")
        for sym, corr_with, c in rejected:
            ret = coin_data[sym]["total_ret"]
            rc = "green" if ret >= 0 else "red"
            console.print(
                f"    {sym:<14} ret[{rc}]{ret:+.1f}%[/{rc}]  "
                f"corr({corr_with})=[{_corr_color(c)}]{c:+.2f}[/{_corr_color(c)}]"
            )

    if output:
        import csv
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([""] + ok_syms)
            for si in ok_syms:
                writer.writerow([si] + [f"{corr[(si, sj)]:.4f}" for sj in ok_syms])
        console.print(f"\n  [dim]📁 Matrix saved: {out_path}[/dim]")

    console.print(
        f"\n  [bold]Selected {len(selected)}/{len(ok_syms)} coins[/bold]  "
        f"→ next: [cyan]amplitude-portfolio-opt[/cyan]\n"
    )
    console.print(f"  [cyan]{','.join(selected)}[/cyan]\n")
