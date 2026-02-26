"""RunResult — standardised backtest output, compatible with engine_v2."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .order import Trade


@dataclass
class TradeRecord:
    """Flat, serialisable representation of a closed trade (for CSV export)."""

    symbol:        str
    side:          str
    entry_time:    str
    exit_time:     str
    holding_hours: int | None      # (exit_time - entry_time) in whole hours
    entry_price:   float
    exit_price:    float | None
    invest:        float
    pnl:           float | None
    pnl_pct:       float | None
    exit_reason:   str
    tag:           str


@dataclass
class RunResult:
    """Unified backtest result for any strategy / asset class.

    Backwards-compatible with engine_v2.RunResult field names where
    possible so existing reports and tooling keep working.
    """

    # ── Identity ──────────────────────────────────────────────────────
    symbol:         str       = ""
    timeframe:      str       = "1h"
    strategy_name:  str       = ""
    strategy_params: dict     = field(default_factory=dict)
    data_source:    str       = ""
    start:          datetime | None = None
    end:            datetime | None = None

    # ── Capital ───────────────────────────────────────────────────────
    initial_capital: float    = 10_000.0
    final_capital:   float    = 0.0

    @property
    def total_return_pct(self) -> float:
        if self.initial_capital == 0:
            return 0.0
        return (self.final_capital - self.initial_capital) / self.initial_capital * 100

    # ── Trade summary ─────────────────────────────────────────────────
    trades: list["Trade"] = field(default_factory=list, repr=False)

    @property
    def active_trades(self) -> int:
        """All non-cancelled trades (matches engine_v2 semantics: active = result != 'cancelled')."""
        return sum(1 for t in self.trades if t.status != "cancelled")

    @property
    def winning_trades(self) -> int:
        return sum(1 for t in self.trades if (t.pnl or 0) > 0)

    @property
    def losing_trades(self) -> int:
        return sum(1 for t in self.trades if (t.pnl or 0) <= 0 and t.status == "closed")

    @property
    def win_rate(self) -> float:
        n = self.active_trades   # includes pending — matches engine_v2 win_rate = wins / active
        return self.winning_trades / n if n > 0 else 0.0

    @property
    def win_rate_pct(self) -> float:
        return self.win_rate * 100

    # ── Risk metrics ──────────────────────────────────────────────────
    max_drawdown_pct: float = 0.0    # computed by engine after run

    @property
    def profit_factor(self) -> float:
        gross_win  = sum(t.pnl for t in self.trades if (t.pnl or 0) > 0)
        gross_loss = abs(sum(t.pnl for t in self.trades if (t.pnl or 0) < 0))
        if gross_loss == 0:
            return float("inf") if gross_win > 0 else 0.0
        return gross_win / gross_loss

    @property
    def expectancy_pct(self) -> float:
        """Average PnL% per trade."""
        pnls = [t.pnl_pct for t in self.trades if t.pnl_pct is not None]
        return sum(pnls) / len(pnls) if pnls else 0.0

    @property
    def sharpe_ratio(self) -> float:
        """Simplified Sharpe (daily-normalised PnL% series)."""
        pnls = [t.pnl_pct for t in self.trades if t.pnl_pct is not None]
        if len(pnls) < 2:
            return 0.0
        mean = sum(pnls) / len(pnls)
        var  = sum((p - mean) ** 2 for p in pnls) / (len(pnls) - 1)
        std  = math.sqrt(var) if var > 0 else 0.0
        return mean / std if std > 0 else 0.0

    # ── Equity curve ──────────────────────────────────────────────────
    equity_curve: list[tuple[datetime, float]] = field(default_factory=list, repr=False)

    # ── Convenience ───────────────────────────────────────────────────
    error: str = ""

    def trade_records(self) -> list[TradeRecord]:
        """Return flat, serialisable trade records for CSV export.

        Includes cancelled trades (limit order not confirmed) with invest=0,
        so output can be directly compared against engine_v2 CSV.
        """
        # Sort by entry_time so CSV is always chronological
        sorted_trades = sorted(
            self.trades,
            key=lambda t: t.entry_time or datetime.min,
        )
        records = []
        for t in sorted_trades:
            if t.status not in ("closed", "cancelled"):
                continue
            # holding_hours: whole hours between entry and exit
            if t.entry_time and t.exit_time:
                delta = t.exit_time - t.entry_time
                holding_hours: int | None = int(delta.total_seconds() / 3600)
            else:
                holding_hours = None
            records.append(TradeRecord(
                symbol        = t.symbol,
                side          = t.side,
                entry_time    = t.entry_time.strftime("%Y-%m-%d %H:%M:%S") if t.entry_time else "",
                exit_time     = t.exit_time.strftime("%Y-%m-%d %H:%M:%S") if t.exit_time else "",
                holding_hours = holding_hours,
                entry_price   = t.entry_price,
                exit_price    = t.exit_price,
                invest        = t.invest,
                pnl           = t.pnl,
                pnl_pct       = t.pnl_pct,
                exit_reason   = t.exit_reason,
                tag           = t.tag,
            ))
        return records

    def save_csv(self, path: str) -> None:
        """Export trade records (+ one summary row) to a CSV file.

        Creates parent directories automatically.
        A final row with symbol=SUMMARY is appended with aggregate metrics.
        """
        import csv as _csv
        from pathlib import Path

        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)

        records = self.trade_records()
        fieldnames = [
            "symbol", "side", "entry_time", "exit_time", "holding_hours",
            "entry_price", "exit_price", "invest",
            "pnl", "pnl_pct", "exit_reason", "tag",
        ]

        with open(p, "w", newline="", encoding="utf-8") as f:
            writer = _csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow({
                    "symbol":        r.symbol,
                    "side":          r.side,
                    "entry_time":    r.entry_time,
                    "exit_time":     r.exit_time,
                    "holding_hours": r.holding_hours if r.holding_hours is not None else "",
                    "entry_price":   round(r.entry_price, 6) if r.entry_price else "",
                    "exit_price":    round(r.exit_price,  6) if r.exit_price  else "",
                    "invest":        round(r.invest, 4)       if r.invest      else "",
                    "pnl":           round(r.pnl, 4)          if r.pnl         else "",
                    "pnl_pct":       round(r.pnl_pct, 4)     if r.pnl_pct    else "",
                    "exit_reason":   r.exit_reason,
                    "tag":           r.tag,
                })
            # Summary row
            writer.writerow({
                "symbol":      "SUMMARY",
                "side":        self.symbol,
                "entry_time":  str(self.start.date()) if self.start else "",
                "exit_time":   str(self.end.date())   if self.end   else "",
                "entry_price": round(self.initial_capital, 2),
                "exit_price":  round(self.final_capital,   2),
                "invest":      "",
                "pnl":         round(self.final_capital - self.initial_capital, 2),
                "pnl_pct":     round(self.total_return_pct, 4),
                "exit_reason": f"WR={self.win_rate_pct:.1f}%  MaxDD={self.max_drawdown_pct:.1f}%",
                "tag":         f"trades={self.active_trades}",
            })

        print(f"📁 已保存 {len(records)} 笔交易 → {p}")

    def summary_short(self) -> str:
        """One-line summary (for optimizer leaderboards)."""
        return (
            f"{self.symbol} | ret={self.total_return_pct:+.1f}% "
            f"WR={self.win_rate_pct:.0f}% "
            f"trades={self.active_trades} "
            f"PF={self.profit_factor:.2f} "
            f"MaxDD={self.max_drawdown_pct:.1f}%"
        )

    def summary(self) -> str:
        """Full human-readable backtest report (like engine_v2 output)."""
        sep = "=" * 60
        pf  = self.profit_factor
        pf_str = f"{pf:.2f}" if pf != float("inf") else "∞"

        period = ""
        if self.start and self.end:
            period = f"{self.start.date()} → {self.end.date()}"

        lines = [
            sep,
            f"  {self.strategy_name or 'Strategy'}  ·  {self.symbol}  ·  {self.timeframe}",
            f"  Period : {period}",
        ]
        if self.strategy_params:
            params_str = "  ".join(f"{k}={v}" for k, v in self.strategy_params.items())
            lines.append(f"  Params : {params_str}")
        lines += [
            sep,
            f"  Capital      : ${self.initial_capital:>12,.2f}  →  ${self.final_capital:>12,.2f}",
            f"  Total Return : {self.total_return_pct:>+.2f}%",
            f"  Max Drawdown : {self.max_drawdown_pct:.2f}%",
            "",
            f"  Trades (active) : {self.active_trades}",
            f"  Wins / Losses   : {self.winning_trades} / {self.losing_trades}",
            f"  Win Rate        : {self.win_rate_pct:.1f}%",
            f"  Profit Factor   : {pf_str}",
            f"  Expectancy      : {self.expectancy_pct:+.2f}%  per trade",
            f"  Sharpe Ratio    : {self.sharpe_ratio:.3f}",
        ]
        if self.error:
            lines.append(f"\n  ⚠  {self.error}")
        lines.append(sep)
        return "\n".join(lines)

    def print_trades(self, max_rows: int = 50) -> None:
        """Print a per-trade table to stdout."""
        closed = [t for t in self.trades if t.status == "closed"]
        if not closed:
            print("  (no closed trades)")
            return

        print(f"\n  {'#':>3}  {'Entry':^16}  {'Exit':^16}  "
              f"{'Side':^5}  {'Invest':>8}  {'PnL%':>7}  {'Reason'}")
        print(f"  {'-'*72}")
        for i, t in enumerate(closed[:max_rows], 1):
            et = t.entry_time.strftime("%m-%d %H:%M") if t.entry_time else "—"
            xt = t.exit_time.strftime("%m-%d %H:%M")  if t.exit_time  else "—"
            pct = f"{t.pnl_pct:+.1f}%" if t.pnl_pct is not None else "—"
            emoji = "✅" if (t.pnl or 0) > 0 else "❌"
            print(f"  {i:>3}  {et:^16}  {xt:^16}  "
                  f"{t.side:^5}  ${t.invest:>7,.0f}  {pct:>7}  {t.exit_reason} {emoji}")
        if len(closed) > max_rows:
            print(f"  … (+{len(closed) - max_rows} more trades)")
        print()

