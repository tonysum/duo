"""Terminal-based charts for backtest visualization.

Uses rich and plotext for terminal graphics.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from backend.core.time_utils import format_date


def print_equity_curve(
    equity_curve: list[tuple[datetime, Decimal]],
    title: str = "Equity Curve",
    width: int = 60,
    height: int = 15,
    console: Optional[Console] = None,
) -> None:
    """Print ASCII equity curve chart.
    
    Args:
        equity_curve: List of (timestamp, equity) tuples
        title: Chart title
        width: Chart width in characters
        height: Chart height in lines
        console: Rich console instance
    """
    if not equity_curve:
        return
    
    console = console or Console()
    
    # Extract values
    values = [float(eq) for _, eq in equity_curve]
    timestamps = [ts for ts, _ in equity_curve]
    
    min_val = min(values)
    max_val = max(values)
    val_range = max_val - min_val if max_val != min_val else 1
    
    # Sample data if too many points
    if len(values) > width:
        step = len(values) // width
        values = values[::step]
        timestamps = timestamps[::step]
    
    # Build chart
    chart_lines = []
    
    for row in range(height):
        threshold = max_val - (row / (height - 1)) * val_range
        line = ""
        for i, val in enumerate(values):
            if val >= threshold:
                # Check if it's a peak or valley
                prev_val = values[i-1] if i > 0 else val
                next_val = values[i+1] if i < len(values)-1 else val
                
                if val > prev_val and val > next_val:
                    line += "▲"  # Peak
                elif val < prev_val and val < next_val:
                    line += "▼"  # Valley
                else:
                    line += "█"
            else:
                if row == height - 1:
                    line += "─"  # Bottom axis
                else:
                    line += " "
        chart_lines.append(line)
    
    # Add Y-axis labels
    labeled_lines = []
    for i, line in enumerate(chart_lines):
        if i == 0:
            label = f"${max_val:>10,.0f} │"
        elif i == height // 2:
            mid_val = (max_val + min_val) / 2
            label = f"${mid_val:>10,.0f} │"
        elif i == height - 1:
            label = f"${min_val:>10,.0f} │"
        else:
            label = "            │"
        labeled_lines.append(label + line)
    
    # Add X-axis
    x_axis = "            └" + "─" * len(values)
    labeled_lines.append(x_axis)
    
    # Add date labels
    start_date = format_date(timestamps[0])
    end_date = format_date(timestamps[-1])
    date_label = f"             {start_date}" + " " * (len(values) - len(start_date) - len(end_date)) + end_date
    labeled_lines.append(date_label)
    
    # Determine color based on performance
    start_equity = float(equity_curve[0][1])
    end_equity = float(equity_curve[-1][1])
    color = "green" if end_equity >= start_equity else "red"
    
    chart_text = "\n".join(labeled_lines)
    console.print(Panel(
        Text(chart_text, style=color),
        title=f"📈 {title}",
        border_style=color,
    ))


def print_drawdown_chart(
    equity_curve: list[tuple[datetime, Decimal]],
    title: str = "Drawdown",
    width: int = 60,
    height: int = 8,
    console: Optional[Console] = None,
) -> None:
    """Print ASCII drawdown chart.
    
    Shows drawdown as negative bars from 0.
    """
    if not equity_curve:
        return
    
    console = console or Console()
    
    # Calculate drawdown series
    values = [float(eq) for _, eq in equity_curve]
    timestamps = [ts for ts, _ in equity_curve]
    
    drawdowns = []
    peak = values[0]
    for val in values:
        if val > peak:
            peak = val
        dd = ((peak - val) / peak) * 100 if peak > 0 else 0
        drawdowns.append(dd)
    
    max_dd = max(drawdowns) if drawdowns else 0
    
    # Sample if too many points
    if len(drawdowns) > width:
        step = len(drawdowns) // width
        drawdowns = drawdowns[::step]
        timestamps = timestamps[::step]
    
    # Build chart (inverted - 0 at top, max_dd at bottom)
    chart_lines = []
    
    for row in range(height):
        threshold = (row / (height - 1)) * max_dd
        line = ""
        for dd in drawdowns:
            if dd >= threshold:
                line += "▓"
            else:
                if row == 0:
                    line += "─"  # Top axis (0%)
                else:
                    line += " "
        chart_lines.append(line)
    
    # Add Y-axis labels
    labeled_lines = []
    for i, line in enumerate(chart_lines):
        if i == 0:
            label = "      0.0% │"
        elif i == height - 1:
            label = f"   {-max_dd:>5.1f}% │"
        else:
            label = "           │"
        labeled_lines.append(label + line)
    
    chart_text = "\n".join(labeled_lines)
    console.print(Panel(
        Text(chart_text, style="red"),
        title=f"📉 {title}",
        border_style="red",
    ))


def print_monthly_returns(
    equity_curve: list[tuple[datetime, Decimal]],
    console: Optional[Console] = None,
) -> None:
    """Print monthly returns heatmap table."""
    if not equity_curve:
        return
    
    console = console or Console()
    
    # Group by month
    monthly: dict[tuple[int, int], list[float]] = {}
    prev_equity = None
    
    for ts, equity in equity_curve:
        key = (ts.year, ts.month)
        if prev_equity is not None:
            ret = (float(equity) - float(prev_equity)) / float(prev_equity) * 100
            if key not in monthly:
                monthly[key] = []
            monthly[key].append(ret)
        prev_equity = equity
    
    # Calculate monthly totals
    monthly_returns: dict[tuple[int, int], float] = {}
    for key, returns in monthly.items():
        # Compound the daily returns
        total = 1.0
        for r in returns:
            total *= (1 + r / 100)
        monthly_returns[key] = (total - 1) * 100
    
    if not monthly_returns:
        return
    
    # Build table
    table = Table(title="📅 Monthly Returns (%)")
    
    # Get year range
    years = sorted(set(y for y, m in monthly_returns.keys()))
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", 
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    
    table.add_column("Year", style="cyan")
    for month in months:
        table.add_column(month, justify="right", width=6)
    table.add_column("Total", justify="right", style="bold")
    
    for year in years:
        row = [str(year)]
        year_total = 0.0
        
        for month_idx in range(1, 13):
            key = (year, month_idx)
            if key in monthly_returns:
                ret = monthly_returns[key]
                year_total += ret
                color = "green" if ret >= 0 else "red"
                row.append(f"[{color}]{ret:+.1f}[/{color}]")
            else:
                row.append("-")
        
        color = "green" if year_total >= 0 else "red"
        row.append(f"[{color}]{year_total:+.1f}[/{color}]")
        table.add_row(*row)
    
    console.print(table)


def print_trade_distribution(
    trades_pnl: list[float],
    bins: int = 10,
    console: Optional[Console] = None,
) -> None:
    """Print trade PnL distribution histogram."""
    if not trades_pnl:
        return
    
    console = console or Console()
    
    min_pnl = min(trades_pnl)
    max_pnl = max(trades_pnl)
    bin_width = (max_pnl - min_pnl) / bins if max_pnl != min_pnl else 1
    
    # Create bins
    histogram = [0] * bins
    for pnl in trades_pnl:
        bin_idx = min(int((pnl - min_pnl) / bin_width), bins - 1)
        histogram[bin_idx] += 1
    
    max_count = max(histogram)
    bar_width = 30
    
    lines = []
    for i, count in enumerate(histogram):
        bin_start = min_pnl + i * bin_width
        bin_end = bin_start + bin_width
        
        bar_len = int((count / max_count) * bar_width) if max_count > 0 else 0
        color = "green" if bin_start >= 0 else "red"
        
        bar = "█" * bar_len
        label = f"${bin_start:>8.0f} - ${bin_end:>8.0f}"
        lines.append(f"{label} │[{color}]{bar}[/{color}] {count}")
    
    console.print(Panel(
        "\n".join(lines),
        title="📊 Trade PnL Distribution",
    ))
