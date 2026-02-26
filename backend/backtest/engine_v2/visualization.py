"""visualization.py — ASCII terminal equity curve for engine_v2 backtest results.

Zero external dependencies. Uses pure Python to render a compact chart
with peak/trough annotations directly in the terminal.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional


def print_equity_curve(
    equity_curve: list[tuple[datetime, float]],
    initial_capital: float,
    symbol: str = "",
    width: int = 72,
    height: int = 16,
) -> None:
    """Print an ASCII equity curve to stdout.

    Args:
        equity_curve:    List of (datetime, capital) snapshots from Account.
        initial_capital: Starting capital (baseline y=0 line).
        symbol:          Symbol name shown in the header.
        width:           Chart width in characters (default 72).
        height:          Chart height in rows (default 16).
    """
    if not equity_curve or len(equity_curve) < 2:
        print("  [equity curve] — no data to display")
        return

    # ── Extract y-values ──────────────────────────────────────────────
    capitals = [c for _, c in equity_curve]
    y_min = min(capitals + [initial_capital])
    y_max = max(capitals + [initial_capital])

    if y_max == y_min:
        print("  [equity curve] — flat (no variation)")
        return

    # ── Find peak and trough ─────────────────────────────────────────
    peak_val  = max(capitals)
    trough_val = min(capitals)
    peak_idx   = capitals.index(peak_val)
    trough_idx = capitals.index(trough_val)
    peak_time  = equity_curve[peak_idx][0]
    trough_time = equity_curve[trough_idx][0]

    # ── Map capitals to grid rows ─────────────────────────────────────
    n = len(capitals)
    # downsample to width columns
    step = max(1, n // width)
    sampled = capitals[::step][:width]
    baseline_row = _to_row(initial_capital, y_min, y_max, height)

    def _col(v: float) -> int:
        return _to_row(v, y_min, y_max, height)

    # Build grid: height rows x len(sampled) cols
    grid: list[list[str]] = [[" "] * len(sampled) for _ in range(height)]

    # Draw baseline (initial capital)
    if 0 <= baseline_row < height:
        for c in range(len(sampled)):
            if grid[baseline_row][c] == " ":
                grid[baseline_row][c] = "·"

    # Plot equity curve
    for ci, val in enumerate(sampled):
        row = _col(val)
        row = max(0, min(height - 1, row))
        # fill bar from baseline to current value
        r_start = min(baseline_row, row)
        r_end   = max(baseline_row, row)
        for r in range(r_start, r_end + 1):
            grid[r][ci] = "█" if val >= initial_capital else "▄"
        # top marker
        grid[row][ci] = "▀" if val >= initial_capital else "▄"

    # Mark peak & trough
    peak_col   = min(int(peak_idx   / max(n - 1, 1) * (len(sampled) - 1)), len(sampled) - 1)
    trough_col = min(int(trough_idx / max(n - 1, 1) * (len(sampled) - 1)), len(sampled) - 1)
    peak_row   = max(0, min(height - 1, _col(peak_val)   ))
    trough_row = max(0, min(height - 1, _col(trough_val) ))
    grid[peak_row][peak_col]     = "▲"
    grid[trough_row][trough_col] = "▼"

    # ── Render ───────────────────────────────────────────────────────
    label = f"  📈 Equity Curve — {symbol}" if symbol else "  📈 Equity Curve"
    print(label)
    print("  " + "─" * (len(sampled) + 8))

    y_high = y_max
    y_low  = y_min
    for r in range(height - 1, -1, -1):
        # y-axis label every ~4 rows
        show_label = (r == height - 1) or (r == 0) or (r == baseline_row)
        if show_label:
            y_val = y_min + (r / (height - 1)) * (y_max - y_min)
            y_label = f"${y_val:>8,.0f} │"
        else:
            y_label = " " * 9 + "│"
        row_str = "".join(grid[r])
        print("  " + y_label + row_str)

    # x-axis
    x_dates = equity_curve
    t_start = x_dates[0][0].strftime("%Y-%m-%d")
    t_end   = x_dates[-1][0].strftime("%Y-%m-%d")
    print("  " + " " * 9 + "└" + "─" * len(sampled))
    x_row = " " * 10 + t_start + " " * max(0, len(sampled) - len(t_start) - len(t_end)) + t_end
    print("  " + x_row)

    # Legend
    ret_pct = (capitals[-1] - initial_capital) / initial_capital * 100
    peak_pct   = (peak_val   - initial_capital) / initial_capital * 100
    trough_pct = (trough_val - initial_capital) / initial_capital * 100
    print(f"\n  ▲ Peak   : ${peak_val:,.2f} ({peak_pct:+.1f}%)  @ {peak_time.strftime('%Y-%m-%d')}")
    print(f"  ▼ Trough : ${trough_val:,.2f} ({trough_pct:+.1f}%)  @ {trough_time.strftime('%Y-%m-%d')}")
    print(f"  ■ Final  : ${capitals[-1]:,.2f} ({ret_pct:+.1f}%)")
    print()


def _to_row(value: float, y_min: float, y_max: float, height: int) -> int:
    """Map a y-value to a grid row index (0 = bottom, height-1 = top)."""
    if y_max == y_min:
        return height // 2
    ratio = (value - y_min) / (y_max - y_min)
    return int(ratio * (height - 1))
