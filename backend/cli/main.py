"""Main CLI entry point for duo backtest platform.

Usage:
    duo data fetch BTCUSDT --timeframe 1h --start 2024-01-01
    duo data list
    duo backtest run my_strategy.py --symbol BTCUSDT
    duo strategy list
"""

import typer
from rich.console import Console

from backend.cli.commands import data, backtest, strategy, scanner

# Create main app
app = typer.Typer(
    name="duo",
    help="🎯 Crypto futures backtest platform",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

# Register sub-commands
app.add_typer(data.app, name="data", help="📊 Market data management")
app.add_typer(backtest.app, name="backtest", help="🔬 Run backtests")
app.add_typer(strategy.app, name="strategy", help="📈 Strategy management")
app.add_typer(scanner.app, name="scanner", help="🔍 Market scanners")

console = Console()


@app.callback()
def main_callback():
    """
    🎯 [bold blue]duo[/bold blue] - Crypto Futures Backtest Platform
    
    A CLI tool for fetching market data, developing strategies, and running backtests.
    """
    pass


@app.command()
def version():
    """Show version information."""
    console.print("[bold blue]duo[/bold blue] version [green]0.1.0[/green]")


@app.command()
def info():
    """Show system and configuration info."""
    from pathlib import Path
    from rich.table import Table
    
    table = Table(title="System Information", show_header=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value", style="green")
    
    table.add_row("Version", "0.1.0")
    table.add_row("Data Directory", str(Path("data").absolute()))
    table.add_row("Config Directory", str(Path("~/.config/duo").expanduser()))
    
    console.print(table)


if __name__ == "__main__":
    app()
