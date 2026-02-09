"""Scanner CLI commands.

Commands for market scanning and signal discovery.
"""

from datetime import datetime
from typing import Optional

import typer
from rich.console import Console

from backend.scanners.surge import SurgeScanner

app = typer.Typer(
    name="scanner",
    help="🔍 Market scanners for signal discovery",
    no_args_is_help=True,
)

console = Console()


@app.command("surge")
def scan_surge(
    date: Optional[str] = typer.Option(
        None, "--date", "-d", help="Single date to scan (YYYY-MM-DD)"
    ),
    start_date: Optional[str] = typer.Option(
        None, "--start-date", help="Start date for range scan (YYYY-MM-DD)"
    ),
    end_date: Optional[str] = typer.Option(
        None, "--end-date", help="End date for range scan (YYYY-MM-DD)"
    ),
    threshold: float = typer.Option(
        10.0, "--threshold", "-t", help="Minimum surge ratio (default: 10x)"
    ),
    max_ratio: float = typer.Option(
        14008.0, "--max", help="Maximum surge ratio to filter outliers"
    ),
    export_csv: bool = typer.Option(
        False, "--csv", help="Export results to CSV file"
    ),
    output: Optional[str] = typer.Option(
        None, "-o", "--output", help="Output CSV filename"
    ),
):
    """
    🔥 Scan for sell volume surge signals.
    
    Detects when hourly sell volume exceeds a threshold multiple of
    the previous day's average hourly sell volume. High surge ratios
    may indicate unusual selling pressure.
    
    Examples:
    
        duo scanner surge --date 2025-02-07
        
        duo scanner surge --start-date 2025-02-01 --end-date 2025-02-07
        
        duo scanner surge -d 2025-02-07 -t 15 --csv
    """
    # Validate arguments
    if not date and not (start_date and end_date):
        console.print(
            "[red]Error: Provide either --date or both --start-date and --end-date[/red]"
        )
        raise typer.Exit(1)
    
    if date and (start_date or end_date):
        console.print(
            "[yellow]Warning: --date provided, ignoring --start-date/--end-date[/yellow]"
        )
    
    # Validate date formats
    try:
        if date:
            datetime.strptime(date, "%Y-%m-%d")
        if start_date:
            datetime.strptime(start_date, "%Y-%m-%d")
        if end_date:
            datetime.strptime(end_date, "%Y-%m-%d")
    except ValueError as e:
        console.print(f"[red]Invalid date format: {e}[/red]")
        console.print("[dim]Use YYYY-MM-DD format[/dim]")
        raise typer.Exit(1)
    
    # Create scanner
    scanner = SurgeScanner(
        threshold=threshold,
        max_multiple=max_ratio,
        console=console,
    )
    
    console.print(f"\n[bold]🔍 Surge Signal Scanner[/bold]")
    console.print(f"  Threshold: {threshold}x")
    console.print(f"  Max ratio: {max_ratio}x")
    console.print()
    
    all_signals = []
    
    try:
        if date:
            # Single date scan
            result = scanner.scan_date(date)
            all_signals = result.signals
            
            console.print(
                f"[dim]Scanned {result.symbols_scanned} symbols, "
                f"{result.errors} errors[/dim]\n"
            )
        else:
            # Date range scan (validated above that both are present)
            assert start_date is not None and end_date is not None
            results = scanner.scan_date_range(start_date, end_date)
            
            for result in results:
                all_signals.extend(result.signals)
            
            total_scanned = sum(r.symbols_scanned for r in results)
            total_errors = sum(r.errors for r in results)
            
            console.print(
                f"\n[dim]Total: {len(results)} days, "
                f"{total_scanned} symbol-days scanned, "
                f"{total_errors} errors[/dim]\n"
            )
        
        # Display results
        scanner.print_signals(all_signals)
        
        # Export to CSV if requested
        if export_csv and all_signals:
            scanner.export_csv(all_signals, output)
        elif export_csv and not all_signals:
            console.print("[yellow]No signals to export[/yellow]")
            
    except Exception as e:
        console.print(f"\n[red]❌ Scan failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("list")
def list_scanners():
    """List available scanners."""
    console.print("\n[bold]📋 Available Scanners[/bold]\n")
    
    scanners = [
        ("surge", "🔥 Sell volume surge detection", "Detects unusual selling pressure"),
    ]
    
    for name, title, desc in scanners:
        console.print(f"  [cyan]{name}[/cyan] - {title}")
        console.print(f"    [dim]{desc}[/dim]")
    
    console.print("\n[dim]Run 'duo scanner <name> --help' for details[/dim]")
