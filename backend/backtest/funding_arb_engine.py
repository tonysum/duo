"""Self-contained Delta-neutral funding rate arbitrage backtest engine.

Simulates forward arbitrage: BUY spot + SHORT perp simultaneously.
Earns funding payments every 8h when funding rate is positive.

Data sources:
  - Spot price: K1h{SYMBOL} table in PostgreSQL (1h candles)
  - Funding rates: fetched from Binance API (passed in at construction)

Timeline:
  - Iterates through 8h settlement windows (00:00, 08:00, 16:00 UTC)
  - At each settlement: collect funding, check entry/exit conditions
  - Tracks equity curve, closed trades, and running statistics
"""

import csv
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from backend.data.postgres import get_postgres_db
from backend.strategies.funding_arb import (
    ArbPosition,
    ArbTradeRecord,
    FundingArbStrategy,
)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass
class FundingArbEngineConfig:
    """Configuration for the funding arb backtest engine."""

    initial_capital: Decimal = Decimal("10000")
    position_size_pct: float = 0.20        # Fraction of capital per arb
    max_positions: int = 5                 # Max concurrent arb pairs

    # Strategy params (forwarded to FundingArbStrategy)
    entry_rate_threshold: float = 0.001    # 0.1% per 8h
    exit_rate_threshold: float = 0.0003   # 0.03% per 8h
    max_hold_periods: int = 30             # ~10 days
    basis_spread_limit: float = 0.02       # 2% basis divergence
    lookback_periods: int = 3              # Periods to average
    commission_rate: float = 0.0004        # 0.04% taker fee

    # Date range
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Funding rate record (passed in from CLI / API)
# ---------------------------------------------------------------------------

@dataclass
class FundingRateRecord:
    """A single funding rate data point."""

    symbol: str
    funding_rate: float
    funding_time: datetime   # UTC, aligned to 00:00 / 08:00 / 16:00


# ---------------------------------------------------------------------------
# Engine metrics
# ---------------------------------------------------------------------------

@dataclass
class FundingArbMetrics:
    """Performance metrics for a completed funding arb backtest."""

    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_funding_collected: float
    total_basis_pnl: float
    total_commission: float
    total_net_pnl: float
    total_return_pct: float
    max_drawdown_pct: float
    avg_periods_held: float
    avg_funding_per_trade: float
    initial_capital: Decimal
    final_capital: Decimal
    start_date: datetime
    end_date: datetime
    execution_time: float = 0.0


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class FundingArbEngine:
    """Self-contained Delta-neutral funding rate arbitrage backtest engine.

    Usage:
        engine = FundingArbEngine(config, funding_records, verbose=True)
        metrics = engine.run(symbol)
        engine.print_summary()
        engine.generate_report()
    """

    # Settlement hours (UTC)
    SETTLEMENT_HOURS = (0, 8, 16)

    def __init__(
        self,
        config: FundingArbEngineConfig,
        funding_records: list[FundingRateRecord],
        verbose: bool = True,
    ):
        self.config = config
        self.verbose = verbose
        self.console = Console()

        # Build strategy
        self.strategy = FundingArbStrategy(
            entry_rate_threshold=config.entry_rate_threshold,
            exit_rate_threshold=config.exit_rate_threshold,
            max_hold_periods=config.max_hold_periods,
            basis_spread_limit=config.basis_spread_limit,
            lookback_periods=config.lookback_periods,
            commission_rate=config.commission_rate,
        )

        # Sort funding records by time
        self._funding_records = sorted(funding_records, key=lambda r: r.funding_time)

        # Database connection
        self._db = get_postgres_db()
        self._db.connect()

        # State
        self._capital = config.initial_capital
        self._positions: dict[str, ArbPosition] = {}
        self._trades: list[ArbTradeRecord] = []
        self._equity_curve: list[tuple[datetime, Decimal]] = []
        self._symbol: str = ""
        self._last_run_duration: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self, symbol: str) -> FundingArbMetrics:
        """Run the backtest for a single symbol."""
        t0 = time.perf_counter()
        self._symbol = symbol.upper()

        start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
        end = self.config.end_date or datetime(2026, 1, 1, tzinfo=timezone.utc)

        # Build list of all 8h settlement timestamps in range
        settlements = self._build_settlement_times(start, end)

        if self.verbose:
            self.console.print(
                f"\n[bold cyan]Funding Arb Engine — {self._symbol}[/bold cyan]"
            )
            self.console.print(f"Period: {start.date()} → {end.date()}")
            self.console.print(
                f"Capital: ${self.config.initial_capital:,.2f}  "
                f"Position: {self.config.position_size_pct*100:.0f}%  "
                f"Max positions: {self.config.max_positions}"
            )
            self.console.print(
                f"Entry threshold: {self.config.entry_rate_threshold*100:.3f}%  "
                f"Exit threshold: {self.config.exit_rate_threshold*100:.3f}%"
            )
            self.console.print()

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
            disable=not self.verbose,
        ) as progress:
            task = progress.add_task(
                "Processing settlements...", total=len(settlements)
            )
            for ts in settlements:
                self._process_settlement(ts)
                progress.advance(task)

        # Close any remaining positions at end date
        self._close_all_positions(end, "backtest_end")

        self._last_run_duration = time.perf_counter() - t0
        return self._calculate_metrics(start, end)

    def print_summary(self) -> None:
        """Print a rich summary table to the console."""
        if not self._trades:
            self.console.print("[yellow]No trades executed.[/yellow]")
            return

        metrics = self._calculate_metrics(
            self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc),
            self.config.end_date or datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        self.console.print(
            Panel.fit(
                f"[bold]Delta-Neutral Funding Arb — {self._symbol}[/bold]\n\n"
                f"Trades: [cyan]{metrics.total_trades}[/cyan]  "
                f"Win Rate: [cyan]{metrics.win_rate*100:.1f}%[/cyan]\n"
                f"Funding Collected: [green]${metrics.total_funding_collected:,.2f}[/green]\n"
                f"Basis PnL:         [{'green' if metrics.total_basis_pnl >= 0 else 'red'}]"
                f"${metrics.total_basis_pnl:,.2f}[/{'green' if metrics.total_basis_pnl >= 0 else 'red'}]\n"
                f"Commission:        [red]-${abs(metrics.total_commission):,.2f}[/red]\n"
                f"Net PnL:           [{'green' if metrics.total_net_pnl >= 0 else 'red'}]"
                f"${metrics.total_net_pnl:,.2f}[/{'green' if metrics.total_net_pnl >= 0 else 'red'}]\n"
                f"Total Return:      [{'green' if metrics.total_return_pct >= 0 else 'red'}]"
                f"{metrics.total_return_pct:+.2f}%[/{'green' if metrics.total_return_pct >= 0 else 'red'}]\n"
                f"Max Drawdown:      [red]{metrics.max_drawdown_pct:.2f}%[/red]\n"
                f"Avg Hold:          {metrics.avg_periods_held:.1f} periods "
                f"({metrics.avg_periods_held*8/24:.1f} days)\n"
                f"Avg Funding/Trade: ${metrics.avg_funding_per_trade:,.2f}\n"
                f"Final Capital:     ${float(metrics.final_capital):,.2f}\n"
                f"Duration:          {self._last_run_duration:.1f}s",
                title="💰 Funding Arb Results",
            )
        )

        # Per-trade table
        if self._trades:
            table = Table(title="Trade Details")
            table.add_column("Symbol")
            table.add_column("Entry", style="dim")
            table.add_column("Exit", style="dim")
            table.add_column("Periods", justify="right")
            table.add_column("Funding $", justify="right")
            table.add_column("Basis $", justify="right")
            table.add_column("Comm $", justify="right")
            table.add_column("Net PnL $", justify="right")
            table.add_column("Reason")

            for t in self._trades:
                net_color = "green" if t.net_pnl >= 0 else "red"
                table.add_row(
                    t.symbol,
                    t.entry_time.strftime("%m-%d %H:%M"),
                    t.exit_time.strftime("%m-%d %H:%M"),
                    str(t.periods_held),
                    f"${t.total_funding:,.2f}",
                    f"${t.basis_pnl:,.2f}",
                    f"-${abs(t.commission):,.2f}",
                    f"[{net_color}]${t.net_pnl:,.2f}[/{net_color}]",
                    t.exit_reason,
                )
            self.console.print(table)

    def generate_report(self, output_dir: Optional[Path] = None) -> Path:
        """Generate a CSV report of all trades."""
        out_dir = output_dir or Path(".")
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = out_dir / f"funding_arb_{self._symbol}_{ts}.csv"

        with open(csv_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "symbol", "entry_time", "exit_time",
                "spot_entry", "perp_entry", "spot_exit", "perp_exit",
                "position_value", "periods_held",
                "total_funding", "basis_pnl", "spot_pnl", "perp_pnl",
                "commission", "net_pnl", "exit_reason",
                "entry_avg_rate", "exit_avg_rate",
            ])
            for t in self._trades:
                writer.writerow([
                    t.symbol,
                    t.entry_time.isoformat(),
                    t.exit_time.isoformat(),
                    float(t.spot_entry_price),
                    float(t.perp_entry_price),
                    float(t.spot_exit_price),
                    float(t.perp_exit_price),
                    float(t.position_value),
                    t.periods_held,
                    t.total_funding,
                    t.basis_pnl,
                    t.spot_pnl,
                    t.perp_pnl,
                    t.commission,
                    t.net_pnl,
                    t.exit_reason,
                    t.entry_avg_rate,
                    t.exit_avg_rate,
                ])

        return csv_path

    # ------------------------------------------------------------------
    # Core simulation
    # ------------------------------------------------------------------

    def _build_settlement_times(
        self, start: datetime, end: datetime
    ) -> list[datetime]:
        """Build all 8h settlement timestamps in [start, end]."""
        settlements: list[datetime] = []
        # Start from the first settlement at or after start
        current = start.replace(minute=0, second=0, microsecond=0)
        # Round up to next settlement hour
        while current.hour not in self.SETTLEMENT_HOURS:
            current += timedelta(hours=1)

        while current <= end:
            settlements.append(current)
            current += timedelta(hours=8)

        return settlements

    def _process_settlement(self, ts: datetime) -> None:
        """Process one 8h settlement window."""
        symbol = self._symbol

        # Get prices at this settlement time
        spot_price = self._get_spot_price(symbol, ts)
        # For simulation we use spot price as proxy for perp price
        # (real basis is small and tracked via entry_basis)
        perp_price = self._get_perp_price(symbol, ts) or spot_price

        if spot_price is None:
            return  # No data for this period

        # Get funding rate at this settlement
        current_rate = self._get_funding_rate_at(symbol, ts)
        avg_rate = self._get_avg_funding_rate(symbol, ts)

        if current_rate is None or avg_rate is None:
            return  # No funding data

        # --- 1. Process existing positions ---
        to_close: list[tuple[str, str]] = []

        for sym, pos in list(self._positions.items()):
            # Collect funding payment
            payment = self.strategy.calculate_funding_payment(
                pos.position_value, current_rate
            )
            pos.funding_payments.append(payment)
            pos.periods_held += 1

            # Check exit conditions
            exit_reason = self.strategy.should_exit(
                pos, avg_rate, current_rate, spot_price, perp_price
            )
            if exit_reason:
                to_close.append((sym, exit_reason))

        # Execute closes
        for sym, reason in to_close:
            if sym in self._positions:
                self._close_position(sym, spot_price, perp_price, ts, reason, avg_rate)

        # Equity snapshot
        equity = self._calculate_equity(spot_price)
        self._equity_curve.append((ts, equity))

        # --- 2. Check entry conditions ---
        if symbol in self._positions:
            return  # Already holding this symbol
        if len(self._positions) >= self.config.max_positions:
            return  # Max concurrent positions reached

        if not self.strategy.should_enter(avg_rate, current_rate):
            return

        # Open new arb position
        self._open_position(symbol, spot_price, perp_price, ts, avg_rate)

    def _open_position(
        self,
        symbol: str,
        spot_price: Decimal,
        perp_price: Decimal,
        ts: datetime,
        avg_rate: float,
    ) -> None:
        """Open a new Delta-neutral arb position."""
        position_value = self._capital * Decimal(str(self.config.position_size_pct))
        if position_value <= 0 or position_value > self._capital:
            return

        commission = Decimal(str(
            self.strategy.calculate_entry_commission(position_value)
        ))
        total_outlay = position_value + commission
        if total_outlay > self._capital:
            return

        # Deduct position value + entry commission from capital
        self._capital -= total_outlay

        entry_basis = perp_price - spot_price
        pos = ArbPosition(
            symbol=symbol,
            spot_entry_price=spot_price,
            perp_entry_price=perp_price,
            position_value=position_value,
            entry_time=ts,
            entry_basis=entry_basis,
        )
        self._positions[symbol] = pos

        if self.verbose:
            self.console.print(
                f"  [green]OPEN[/green] {symbol} @ spot={float(spot_price):.4f} "
                f"perp={float(perp_price):.4f}  "
                f"rate={avg_rate*100:.4f}%  "
                f"value=${float(position_value):,.2f}"
            )


    def _close_position(
        self,
        symbol: str,
        spot_price: Decimal,
        perp_price: Decimal,
        ts: datetime,
        reason: str,
        avg_rate: float,
    ) -> None:
        """Close an existing arb position and record the trade."""
        pos = self._positions.pop(symbol)

        # Spot leg PnL: we bought spot, now sell
        spot_pnl = float(
            (spot_price - pos.spot_entry_price) / pos.spot_entry_price
            * pos.position_value
        )

        # Perp leg PnL: we shorted perp, now close
        perp_pnl = float(
            (pos.perp_entry_price - perp_price) / pos.perp_entry_price
            * pos.position_value
        )

        # Basis PnL = spot_pnl + perp_pnl (should be near zero for delta-neutral)
        basis_pnl = spot_pnl + perp_pnl

        # Exit commission
        exit_commission = self.strategy.calculate_exit_commission(pos.position_value)

        # Net PnL
        total_funding = pos.total_funding_collected
        net_pnl = total_funding + basis_pnl - exit_commission

        # Return position value + net PnL to capital
        self._capital += pos.position_value + Decimal(str(net_pnl))

        # Get entry avg rate for reporting
        entry_avg_rate = self._get_avg_funding_rate(symbol, pos.entry_time) or 0.0

        record = ArbTradeRecord(
            symbol=symbol,
            entry_time=pos.entry_time,
            exit_time=ts,
            spot_entry_price=pos.spot_entry_price,
            perp_entry_price=pos.perp_entry_price,
            spot_exit_price=spot_price,
            perp_exit_price=perp_price,
            position_value=pos.position_value,
            periods_held=pos.periods_held,
            total_funding=total_funding,
            basis_pnl=basis_pnl,
            spot_pnl=spot_pnl,
            perp_pnl=perp_pnl,
            commission=exit_commission,
            net_pnl=net_pnl,
            exit_reason=reason,
            entry_avg_rate=entry_avg_rate,
            exit_avg_rate=avg_rate,
        )
        self._trades.append(record)

        if self.verbose:
            color = "green" if net_pnl >= 0 else "red"
            self.console.print(
                f"  [{color}]CLOSE[/{color}] {symbol}  "
                f"funding=${total_funding:,.2f}  "
                f"basis=${basis_pnl:,.2f}  "
                f"net=[{color}]${net_pnl:,.2f}[/{color}]  "
                f"({reason})"
            )

    def _close_all_positions(
        self, ts: datetime, reason: str
    ) -> None:
        """Force-close all open positions at end of backtest."""
        for symbol in list(self._positions.keys()):
            spot_price = self._get_spot_price(symbol, ts) or self._positions[symbol].spot_entry_price
            perp_price = self._get_perp_price(symbol, ts) or spot_price
            avg_rate = self._get_avg_funding_rate(symbol, ts) or 0.0
            self._close_position(symbol, spot_price, perp_price, ts, reason, avg_rate)

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------

    def _calculate_equity(self, current_price: Optional[Decimal]) -> Decimal:
        """Calculate current equity including open position mark-to-market."""
        equity = self._capital
        for pos in self._positions.values():
            # Add back position value (it's not in capital while open)
            equity += pos.position_value
            # Add unrealized funding collected so far
            equity += Decimal(str(pos.total_funding_collected))
        return equity

    def _calculate_metrics(
        self, start: datetime, end: datetime
    ) -> FundingArbMetrics:
        """Compute summary metrics from completed trades."""
        if not self._trades:
            return FundingArbMetrics(
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                total_funding_collected=0.0,
                total_basis_pnl=0.0,
                total_commission=0.0,
                total_net_pnl=0.0,
                total_return_pct=0.0,
                max_drawdown_pct=0.0,
                avg_periods_held=0.0,
                avg_funding_per_trade=0.0,
                initial_capital=self.config.initial_capital,
                final_capital=self._capital,
                start_date=start,
                end_date=end,
                execution_time=self._last_run_duration,
            )

        winning = [t for t in self._trades if t.net_pnl > 0]
        losing = [t for t in self._trades if t.net_pnl <= 0]

        total_funding = sum(t.total_funding for t in self._trades)
        total_basis = sum(t.basis_pnl for t in self._trades)
        total_comm = sum(t.commission for t in self._trades)
        total_net = sum(t.net_pnl for t in self._trades)

        initial = float(self.config.initial_capital)
        total_return_pct = (total_net / initial) * 100

        # Max drawdown from equity curve
        max_dd = 0.0
        if self._equity_curve:
            peak = float(self._equity_curve[0][1])
            for _, eq in self._equity_curve:
                eq_f = float(eq)
                if eq_f > peak:
                    peak = eq_f
                dd = (peak - eq_f) / peak * 100 if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd

        avg_periods = sum(t.periods_held for t in self._trades) / len(self._trades)
        avg_funding = total_funding / len(self._trades)

        return FundingArbMetrics(
            total_trades=len(self._trades),
            winning_trades=len(winning),
            losing_trades=len(losing),
            win_rate=len(winning) / len(self._trades),
            total_funding_collected=total_funding,
            total_basis_pnl=total_basis,
            total_commission=total_comm,
            total_net_pnl=total_net,
            total_return_pct=total_return_pct,
            max_drawdown_pct=max_dd,
            avg_periods_held=avg_periods,
            avg_funding_per_trade=avg_funding,
            initial_capital=self.config.initial_capital,
            final_capital=self._capital,
            start_date=start,
            end_date=end,
            execution_time=self._last_run_duration,
        )

    # ------------------------------------------------------------------
    # Data access
    # ------------------------------------------------------------------

    def _get_spot_price(
        self, symbol: str, dt: datetime
    ) -> Optional[Decimal]:
        """Get 1h spot close price at or before dt from PostgreSQL."""
        try:
            table = f"K1h{symbol.upper()}"
            ts = int(dt.timestamp() * 1000)
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT close FROM "{table}" '
                    f"WHERE open_time <= %s ORDER BY open_time DESC LIMIT 1",
                    [ts],
                )
                row = cur.fetchone()
            return Decimal(str(row[0])) if row else None
        except Exception:
            return None

    def _get_perp_price(
        self, symbol: str, dt: datetime
    ) -> Optional[Decimal]:
        """Get perp price — uses spot as proxy (basis tracked separately)."""
        # In a real system this would query a separate perp K-line table.
        # For simulation, spot price is a good proxy since basis is small.
        return self._get_spot_price(symbol, dt)

    def _get_funding_rate_at(
        self, symbol: str, ts: datetime
    ) -> Optional[float]:
        """Get the funding rate at exactly this settlement timestamp."""
        ts_aware = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        for r in reversed(self._funding_records):
            rt = r.funding_time if r.funding_time.tzinfo else r.funding_time.replace(tzinfo=timezone.utc)
            if rt <= ts_aware:
                return r.funding_rate
        return None

    def _get_avg_funding_rate(
        self, symbol: str, ts: datetime
    ) -> Optional[float]:
        """Get average funding rate over the last N distinct settlement periods.

        Iterates backwards through sorted records, collecting one rate per
        unique settlement timestamp to avoid double-counting duplicates.
        """
        ts_aware = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        recent: list[float] = []
        seen_times: set[datetime] = set()
        for r in reversed(self._funding_records):
            rt = r.funding_time if r.funding_time.tzinfo else r.funding_time.replace(tzinfo=timezone.utc)
            if rt <= ts_aware and rt not in seen_times:
                seen_times.add(rt)
                recent.append(r.funding_rate)
                if len(recent) >= self.config.lookback_periods:
                    break
        if not recent:
            return None
        return sum(recent) / len(recent)
