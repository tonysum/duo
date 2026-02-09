"""Strategy management CLI commands.

Commands for listing, validating, and creating strategies.
"""

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.syntax import Syntax

app = typer.Typer(no_args_is_help=True)
console = Console()


STRATEGY_TEMPLATE = '''"""
{name} Strategy

{description}
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class {class_name}(BaseStrategy):
    """
    {description}
    """
    
    def __init__(self, **params):
        super().__init__(**params)
        # Define your strategy parameters here
        self.param1 = params.get("param1", 20)
        self.param2 = params.get("param2", 50)
    
    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """
        Called for each new candle. Return a Signal or None.
        
        Args:
            candle: The latest OHLCV candle
            
        Returns:
            Signal if a trade should be made, None otherwise
        """
        # Implement your strategy logic here
        # Example: Simple moving average crossover
        
        # Add candle to internal buffer
        self.add_candle(candle)
        
        # Need enough history
        if len(self.candles) < self.param2:
            return None
        
        # Calculate indicators
        # short_ma = self.sma(self.param1)
        # long_ma = self.sma(self.param2)
        
        # Generate signals
        # if short_ma > long_ma and self.prev_short_ma <= self.prev_long_ma:
        #     return Signal(
        #         timestamp=candle.timestamp,
        #         symbol=candle.symbol,
        #         signal_type=SignalType.LONG,
        #         price=candle.close,
        #     )
        
        return None
    
    @property
    def name(self) -> str:
        return "{name}"
    
    @property  
    def description(self) -> str:
        return "{description}"
'''


@app.command("list")
def list_strategies(
    directory: Path = typer.Option(Path("strategies"), "-d", "--dir", help="Strategies directory"),
):
    """
    📋 List available strategies.
    """
    if not directory.exists():
        console.print(f"[yellow]Strategies directory not found: {directory}[/yellow]")
        console.print(f"Create it with: [cyan]mkdir {directory}[/cyan]")
        return
    
    strategies = list(directory.glob("*.py"))
    strategies = [s for s in strategies if not s.name.startswith("_")]
    
    if not strategies:
        console.print("[yellow]No strategies found.[/yellow]")
        console.print(f"Create one with: [cyan]duo strategy new my_strategy[/cyan]")
        return
    
    table = Table(title="📈 Available Strategies")
    table.add_column("Name", style="cyan")
    table.add_column("File", style="dim")
    table.add_column("Size", justify="right")
    
    for strat in sorted(strategies):
        size = strat.stat().st_size
        table.add_row(strat.stem, str(strat), f"{size:,} bytes")
    
    console.print(table)


@app.command("new")
def new_strategy(
    name: str = typer.Argument(..., help="Strategy name"),
    directory: Path = typer.Option(Path("strategies"), "-d", "--dir", help="Output directory"),
    description: str = typer.Option("A custom trading strategy", "--desc", help="Strategy description"),
):
    """
    ✨ Create a new strategy from template.
    
    Examples:
        duo strategy new sma_crossover
        duo strategy new momentum --desc "Momentum-based strategy"
    """
    directory.mkdir(parents=True, exist_ok=True)
    
    # Convert name to class name
    class_name = "".join(word.capitalize() for word in name.replace("-", "_").split("_"))
    if not class_name.endswith("Strategy"):
        class_name += "Strategy"
    
    content = STRATEGY_TEMPLATE.format(
        name=name.replace("_", " ").title(),
        class_name=class_name,
        description=description,
    )
    
    file_path = directory / f"{name}.py"
    
    if file_path.exists():
        overwrite = typer.confirm(f"{file_path} already exists. Overwrite?")
        if not overwrite:
            raise typer.Abort()
    
    file_path.write_text(content)
    console.print(f"✅ Created strategy: [cyan]{file_path}[/cyan]")
    
    # Show the generated code
    console.print("\n[dim]Generated code:[/dim]")
    syntax = Syntax(content, "python", theme="monokai", line_numbers=True)
    console.print(syntax)


@app.command("validate")
def validate_strategy(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
):
    """
    ✔️  Validate a strategy file.
    """
    if not strategy.exists():
        console.print(f"[red]❌ File not found: {strategy}[/red]")
        raise typer.Exit(1)
    
    console.print(f"Validating [cyan]{strategy}[/cyan]...")
    
    try:
        # Try to compile the file
        code = strategy.read_text()
        compile(code, strategy, "exec")
        console.print("  ✅ Syntax OK")
        
        # TODO: Add more validation
        # - Check for required methods
        # - Validate parameter types
        # - Run a quick test
        
        console.print("\n[green]Strategy is valid![/green]")
        
    except SyntaxError as e:
        console.print(f"  [red]❌ Syntax error at line {e.lineno}: {e.msg}[/red]")
        raise typer.Exit(1)


@app.command("show")
def show_strategy(
    strategy: Path = typer.Argument(..., help="Path to strategy file"),
):
    """
    👁️  Display strategy source code.
    """
    if not strategy.exists():
        console.print(f"[red]❌ File not found: {strategy}[/red]")
        raise typer.Exit(1)
    
    code = strategy.read_text()
    syntax = Syntax(code, "python", theme="monokai", line_numbers=True)
    console.print(syntax)
