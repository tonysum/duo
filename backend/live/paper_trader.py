"""Paper Trader — main service orchestrating scanner, executor, and monitor.

Runs three concurrent async loops:
  1. LiveSurgeScanner → signal_queue (every hour)
  2. Signal consumer → PaperOrderExecutor (entry logic)
  3. PositionMonitor (every 30s, exit logic)
  4. Equity snapshots (every hour)
"""

import asyncio
import logging
import signal
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from rich.console import Console
from rich.table import Table

from backend.core.time_utils import utc_now
from backend.live.live_config import LiveTradingConfig
from backend.live.live_scanner import LiveSurgeScanner
from backend.live.paper_executor import PaperOrderExecutor
from backend.live.paper_store import PaperStore
from backend.live.position_monitor import PositionMonitor
from backend.models.client import BinanceFuturesClient

logger = logging.getLogger(__name__)


class PaperTrader:
    """Paper Trading main service.

    Orchestrates signal scanning, order execution, and position monitoring
    into a single async application with graceful shutdown.
    """

    def __init__(
        self,
        config: Optional[LiveTradingConfig] = None,
        verbose: bool = True,
    ):
        self.config = config or LiveTradingConfig()
        self.verbose = verbose
        self.console = Console()
        self._running = False
        self._main_task: Optional[asyncio.Task] = None

        # Shared Binance client
        self.client = BinanceFuturesClient()

        # Signal queue (scanner → executor)
        self.signal_queue: asyncio.Queue = asyncio.Queue()

        # Components
        self.store = PaperStore(self.config.paper_db_path)
        self.executor = PaperOrderExecutor(
            config=self.config,
            store=self.store,
            client=self.client,
            console=self.console,
        )
        self.scanner = LiveSurgeScanner(
            config=self.config,
            signal_queue=self.signal_queue,
            client=self.client,
            console=self.console,
        )
        self.monitor = PositionMonitor(
            config=self.config,
            store=self.store,
            executor=self.executor,
            client=self.client,
            console=self.console,
        )

    async def start(self):
        """Start all sub-services concurrently."""
        self._running = True

        # Restore state from persistent store
        self.executor.restore_state()

        if self.verbose:
            self._print_banner()

        # Register signal handlers — cancel the main task directly
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._handle_shutdown)

        # BinanceFuturesClient requires async with to init HTTP session
        async with self.client:
            try:
                self._main_task = asyncio.current_task()
                await asyncio.gather(
                    self.scanner.run_forever(),
                    self._process_signals(),
                    self.monitor.run_forever(),
                    self._snapshot_equity_periodically(),
                )
            except asyncio.CancelledError:
                logger.info("PaperTrader cancelled")
            finally:
                self._cleanup()

    def _handle_shutdown(self):
        """Signal handler: cancel the main task to stop all coroutines immediately."""
        self.console.print("\n[bold yellow]⏹ Shutting down Paper Trader...[/bold yellow]")
        self._running = False
        if self._main_task and not self._main_task.done():
            self._main_task.cancel()

    def _cleanup(self):
        """Close non-async resources (client is closed by async with)."""
        self.executor.cleanup()
        self.store.close()
        self.console.print("[dim]Resources cleaned up.[/dim]")

    # ------------------------------------------------------------------
    # Signal Consumer
    # ------------------------------------------------------------------

    async def _process_signals(self):
        """Consume signals from the queue and attempt entries."""
        while self._running:
            try:
                # Wait for signal with timeout to allow shutdown checks
                try:
                    sig = await asyncio.wait_for(self.signal_queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    continue

                self.console.print(
                    f"\n[cyan]📡 Signal: {sig.symbol}[/cyan] "
                    f"(surge: {sig.surge_ratio:.1f}x, price: {sig.price:.6f})"
                )

                # Wait 1 hour for confirmation (same as backtest's confirmation_time logic)
                # In live mode, the scanner already checks the *completed* hourly kline,
                # so the signal is already "confirmed". Execute immediately.
                await self.executor.execute_entry(sig)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Signal processing error: %s", e, exc_info=True)

    # ------------------------------------------------------------------
    # Equity Snapshots
    # ------------------------------------------------------------------

    async def _snapshot_equity_periodically(self):
        """Record equity snapshots every hour."""
        while self._running:
            try:
                positions = self.store.get_open_positions()
                equity = self.executor.capital
                # Add unrealized PnL for open positions
                for pos in positions:
                    try:
                        ticker = await self.client.get_ticker_price(pos.symbol)
                        entry_p = Decimal(pos.entry_price)
                        size = Decimal(pos.size)
                        unrealized = (entry_p - ticker.price) * size  # SHORT
                        equity += unrealized
                    except Exception:
                        pass

                self.store.save_equity_snapshot(
                    equity=equity,
                    cash=self.executor.capital,
                    open_positions=len(positions),
                )
            except Exception as e:
                logger.error("Equity snapshot error: %s", e)

            await asyncio.sleep(3600)  # Every hour

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def _print_banner(self):
        """Print startup banner."""
        self.console.print()
        self.console.print("[bold cyan]" + "=" * 60 + "[/bold cyan]")
        self.console.print("[bold cyan]🚀 Paper Trader — Surge Short V2[/bold cyan]")
        self.console.print("[bold cyan]" + "=" * 60 + "[/bold cyan]")
        self.console.print(f"  Capital:      ${self.executor.capital:,.2f}")
        self.console.print(f"  Leverage:     {self.config.leverage}x")
        self.console.print(f"  Position:     {self.config.position_size_pct:.1%}")
        self.console.print(f"  Max pos:      {self.config.max_positions}")
        self.console.print(f"  TP:           {self.config.strong_tp_pct}/{self.config.medium_tp_pct}/{self.config.weak_tp_pct}%")
        self.console.print(f"  SL:           {self.config.stop_loss_pct}%")
        self.console.print(f"  Max hold:     {self.config.max_hold_hours}h")
        self.console.print(f"  Surge thr:    {self.config.surge_threshold}x")
        self.console.print(f"  Scan intv:    {self.config.scan_interval_seconds}s")
        self.console.print(f"  Monitor intv: {self.config.monitor_interval_seconds}s")

        open_positions = self.store.position_count()
        total_trades = self.store.get_trade_count()
        self.console.print(f"  Open pos:     {open_positions}")
        self.console.print(f"  Total trades: {total_trades}")
        self.console.print("[bold cyan]" + "=" * 60 + "[/bold cyan]")
        self.console.print()


# ------------------------------------------------------------------
# Status / Trades Display Helpers
# ------------------------------------------------------------------

def print_status(config: Optional[LiveTradingConfig] = None):
    """Print current paper trading status."""
    cfg = config or LiveTradingConfig()
    console = Console()
    store = PaperStore(cfg.paper_db_path)

    # Capital
    capital = store.get_state("capital", str(cfg.initial_capital))
    console.print(f"\n[bold]💰 Capital: ${Decimal(capital):,.2f}[/bold]")

    # Open positions
    positions = store.get_open_positions()
    if positions:
        table = Table(title=f"📊 Open Positions ({len(positions)})")
        table.add_column("Symbol", style="cyan")
        table.add_column("Entry Price", justify="right")
        table.add_column("Entry Time", style="dim")
        table.add_column("Margin", justify="right")
        table.add_column("TP%", justify="right")
        table.add_column("Strength", style="yellow")
        table.add_column("Status")
        table.add_column("Surge", justify="right", style="red")

        for pos in positions:
            table.add_row(
                pos.symbol,
                f"${Decimal(pos.entry_price):,.6f}",
                pos.entry_time[:19],
                f"${Decimal(pos.margin):,.2f}",
                f"{pos.tp_pct:.0f}%",
                pos.strength,
                pos.status,
                f"{pos.signal_surge_ratio:.1f}x",
            )
        console.print(table)
    else:
        console.print("[dim]No open positions.[/dim]")

    store.close()


def print_trades(config: Optional[LiveTradingConfig] = None, limit: int = 20):
    """Print recent paper trades."""
    cfg = config or LiveTradingConfig()
    console = Console()
    store = PaperStore(cfg.paper_db_path)

    trades = store.get_trades(limit=limit)
    if trades:
        table = Table(title=f"📈 Recent Trades (last {len(trades)})")
        table.add_column("Symbol", style="cyan")
        table.add_column("Entry", justify="right")
        table.add_column("Exit", justify="right")
        table.add_column("PnL", justify="right")
        table.add_column("PnL%", justify="right")
        table.add_column("Hours", justify="right")
        table.add_column("Reason", style="dim")
        table.add_column("Strength", style="yellow")

        for t in trades:
            pnl = Decimal(t.pnl)
            pnl_pct = Decimal(t.pnl_pct)
            color = "green" if pnl > 0 else "red"
            table.add_row(
                t.symbol,
                f"${Decimal(t.entry_price):,.6f}",
                f"${Decimal(t.exit_price):,.6f}",
                f"[{color}]${pnl:+,.2f}[/{color}]",
                f"[{color}]{pnl_pct:+.2f}%[/{color}]",
                f"{t.hold_hours:.1f}",
                t.exit_reason,
                t.coin_strength,
            )
        console.print(table)

        # Summary
        total_pnl = sum(Decimal(t.pnl) for t in trades)
        wins = sum(1 for t in trades if Decimal(t.pnl) > 0)
        console.print(
            f"\n  Total PnL: ${total_pnl:+,.2f}  |  "
            f"Win rate: {wins}/{len(trades)} ({wins/len(trades)*100:.0f}%)"
        )
    else:
        console.print("[dim]No trades yet.[/dim]")

    store.close()
