"""Unified Amplitude Predictor backtest engine.

Supports two models via the `model` parameter:

  model="btc"    — BTC swing-detection model
                   State machine: searching → cooling → consolidating → monitoring → searching
                   Level determined by real-time 24h swing detection.

  model="weekly" — ETH/SOL weekly-amplitude model
                   State machine: ready → consolidating → monitoring → cooling → ready
                   Level determined by previous 7-day high/low amplitude.

Usage:
    from backend.strategies.btc_amplitude import BTCAmplitudeStrategy, DEFAULT_AMPLITUDE_LEVELS
    from backend.strategies.eth_amplitude import ETHAmplitudeStrategy, ETH_AMPLITUDE_LEVELS

    # BTC
    config = AmplitudeEngineConfig(consolidation_threshold=1.3)
    engine = AmplitudeEngine(config, BTCAmplitudeStrategy(...), model="btc")
    metrics = engine.run("BTCUSDT")

    # ETH / SOL
    config = AmplitudeEngineConfig(consolidation_threshold=1.5)
    engine = AmplitudeEngine(config, ETHAmplitudeStrategy(...), model="weekly")
    metrics = engine.run("ETHUSDT")
"""

from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from backend.data.postgres import get_postgres_db
from backend.strategies.btc_amplitude import (
    AmplitudeTrade,
    BTCAmplitudeStrategy,
    Candle,
    DEFAULT_AMPLITUDE_LEVELS,
)
from backend.strategies.eth_amplitude import ETHAmplitudeStrategy, ETH_AMPLITUDE_LEVELS


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeEngineConfig:
    """Unified configuration for the Amplitude backtest engine.

    Shared parameters apply to both models.
    BTC-specific and weekly-specific parameters are only used by their
    respective state machines.
    """

    # ── Shared ────────────────────────────────────────────────────────────
    initial_capital: float = 10_000.0
    cooling_period_hours: int = 10
    consolidation_hours: int = 4
    cycle_days: int = 15               # Max days to wait for breakout before timeout

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    # ── BTC model (model="btc") ───────────────────────────────────────────
    consolidation_threshold: float = 1.3   # % tight-range threshold (BTC default)

    # ── Weekly model (model="weekly") ─────────────────────────────────────
    weekly_lookback_days: int = 7          # Days to look back for weekly amplitude
    # consolidation_threshold is also used by weekly model (ETH=1.5, SOL=2.2)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeMetrics:
    """Summary metrics from a completed backtest run."""

    total_signals: int
    active_trades: int          # Excluding cancelled
    winning_trades: int
    losing_trades: int
    cancelled_trades: int
    win_rate: float
    initial_capital: float
    final_capital: float
    total_profit: float
    total_return_pct: float
    max_drawdown_pct: float
    avg_holding_hours: float
    execution_time: float = 0.0

    # Per-level breakdown: {level_key: {'trades': N, 'wins': N, 'profit': X}}
    level_stats: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class AmplitudeEngine:
    """Unified Amplitude Predictor backtest engine.

    Supports BTC swing-detection model and ETH/SOL weekly-amplitude model.

    Args:
        config:  AmplitudeEngineConfig with shared + model-specific params.
        strategy: BTCAmplitudeStrategy or ETHAmplitudeStrategy instance.
        model:   "btc" or "weekly".
        verbose: Whether to print Rich progress/detail output.
    """

    def __init__(
        self,
        config: AmplitudeEngineConfig,
        strategy,                   # BTCAmplitudeStrategy | ETHAmplitudeStrategy
        model: str = "btc",
        verbose: bool = True,
    ):
        if model not in ("btc", "weekly"):
            raise ValueError(f"model must be 'btc' or 'weekly', got {model!r}")

        self.config = config
        self.strategy = strategy
        self.model = model
        self.verbose = verbose
        self.console = Console()

        self._db = get_postgres_db()
        self._db.connect()

        # Runtime state (reset on each run())
        self._symbol: str = ""
        self._candles_1h: list[Candle] = []
        self._trades: list[AmplitudeTrade] = []
        self._capital: float = config.initial_capital
        self._equity_curve: list[tuple[datetime, float]] = []
        self._last_run_duration: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self, symbol: str) -> AmplitudeMetrics:
        """Run the full backtest for one symbol."""
        t0 = time.perf_counter()
        self._symbol = symbol.upper()
        self._trades = []
        self._capital = self.config.initial_capital
        self._equity_curve = []

        start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
        end = self.config.end_date or datetime.now(tz=timezone.utc)

        model_label = "BTC Swing" if self.model == "btc" else "Weekly"
        if self.verbose:
            self.console.print(
                f"\n[bold cyan]Amplitude Engine ({model_label}) — {self._symbol}[/bold cyan]"
            )
            self.console.print(f"Period: {start.date()} → {end.date()}")
            extra = (
                f"  Weekly lookback: {self.config.weekly_lookback_days}d"
                if self.model == "weekly" else ""
            )
            self.console.print(
                f"Capital: ${self.config.initial_capital:,.2f}  "
                f"Cooling: {self.config.cooling_period_hours}h  "
                f"Consolidation: {self.config.consolidation_threshold:.1f}%"
                f"{extra}"
            )
            self.console.print()

        # Load 1h candles
        self._candles_1h = self._load_1h_candles(self._symbol, start, end)
        if not self._candles_1h:
            self.console.print(f"[red]No 1h candle data for {self._symbol}[/red]")
            self._last_run_duration = time.perf_counter() - t0
            return self._calculate_metrics(start, end)

        if self.verbose:
            self.console.print(
                f"[dim]Loaded {len(self._candles_1h)} 1h candles[/dim]\n"
            )

        # Run the appropriate state machine
        if self.model == "btc":
            self._run_btc_state_machine()
        else:
            self._run_weekly_state_machine()

        # Analyse trades (fill results via 5m candles)
        self._analyse_trades()

        self._last_run_duration = time.perf_counter() - t0
        return self._calculate_metrics(start, end)

    def print_summary(self) -> None:
        """Print Rich summary panel + per-level table + trade detail table."""
        active = [t for t in self._trades if t.result != "cancelled"]
        if not active:
            self.console.print("[yellow]No active trades.[/yellow]")
            return

        metrics = self._calculate_metrics(
            self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc),
            self.config.end_date or datetime.now(tz=timezone.utc),
        )

        model_label = "BTC Swing" if self.model == "btc" else "Weekly"
        net_color = "green" if metrics.total_profit >= 0 else "red"
        self.console.print(Panel.fit(
            f"[bold]Amplitude ({model_label}) — {self._symbol}[/bold]\n\n"
            f"Signals:       [cyan]{metrics.total_signals}[/cyan]  "
            f"(Active: {metrics.active_trades}, Cancelled: {metrics.cancelled_trades})\n"
            f"Win Rate:      [cyan]{metrics.win_rate*100:.1f}%[/cyan]  "
            f"({metrics.winning_trades}W / {metrics.losing_trades}L)\n"
            f"Net PnL:       [{net_color}]${metrics.total_profit:,.2f}[/{net_color}]  "
            f"({metrics.total_return_pct:+.2f}%)\n"
            f"Max Drawdown:  [red]{metrics.max_drawdown_pct:.2f}%[/red]\n"
            f"Avg Hold:      {metrics.avg_holding_hours:.1f}h\n"
            f"Final Capital: ${metrics.final_capital:,.2f}\n"
            f"Duration:      {self._last_run_duration:.1f}s",
            title="📊 Amplitude Backtest Results",
        ))

        # Per-level table
        table = Table(title="Per-Level Breakdown")
        table.add_column("Level")
        table.add_column("Leverage", justify="right")
        table.add_column("Trades", justify="right")
        table.add_column("Wins", justify="right")
        table.add_column("Win%", justify="right")
        table.add_column("PnL $", justify="right")

        for lv in self.strategy.levels[::-1]:
            s = metrics.level_stats.get(lv.key, {})
            if s.get("trades", 0) == 0:
                continue
            wins = s.get("wins", 0)
            total = s["trades"]
            pnl = s.get("profit", 0.0)
            pnl_color = "green" if pnl >= 0 else "red"
            table.add_row(
                lv.name,
                f"{lv.leverage}x",
                str(total),
                str(wins),
                f"{wins/total*100:.0f}%",
                f"[{pnl_color}]${pnl:,.2f}[/{pnl_color}]",
            )
        self.console.print(table)

        # Trade detail table (last 20 resolved trades)
        detail = Table(title="Trade Details (last 20)")
        detail.add_column("Time")
        detail.add_column("Dir")
        detail.add_column("Level")
        detail.add_column("Entry $", justify="right")
        detail.add_column("Result")
        detail.add_column("Hold h", justify="right")
        detail.add_column("PnL $", justify="right")
        detail.add_column("Capital $", justify="right")

        shown = [t for t in self._trades if t.result not in ("cancelled", "pending")][-20:]
        for t in shown:
            color = "green" if t.result == "success" else "red"
            lv = self.strategy.level_map.get(t.level)
            detail.add_row(
                t.entry_time.strftime("%m-%d %H:%M"),
                "↑" if t.direction == "long" else "↓",
                lv.name if lv else t.level,
                f"${t.entry_price:,.0f}",
                f"[{color}]{'✅' if t.result=='success' else '❌'}[/{color}]",
                str(t.holding_hours or 0),
                f"[{color}]${t.profit_amount:,.2f}[/{color}]",
                f"${t.capital_after:,.2f}",
            )
        self.console.print(detail)

    def generate_report(self, output_dir: Optional[Path] = None, prefix: str = "") -> Path:
        """Write CSV trade report.

        Args:
            output_dir: Directory to write the report to (default: reports/).
            prefix:     Filename prefix, e.g. "btc_amplitude" or "eth_amplitude".
        """
        out_dir = output_dir or Path("reports")
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        name_prefix = prefix or f"{self.model}_amplitude"
        csv_path = out_dir / f"{name_prefix}_{self._symbol}_{ts}.csv"

        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "entry_time", "direction", "level", "leverage",
                "entry_price", "base_price", "target_price", "stop_loss_price",
                "invest_amount", "position_size",
                "result", "exit_time", "exit_price", "holding_hours",
                "profit_pct", "profit_amount", "capital_after",
            ])
            for t in self._trades:
                writer.writerow([
                    t.entry_time.strftime("%Y-%m-%d %H:%M:%S") if t.entry_time else "",
                    t.direction,
                    t.level,
                    t.leverage,
                    t.entry_price,
                    t.base_price,
                    t.target_price,
                    t.stop_loss_price,
                    t.invest_amount,
                    t.position_size,
                    t.result,
                    t.exit_time.strftime("%Y-%m-%d %H:%M:%S") if t.exit_time else "",
                    t.exit_price if t.exit_price is not None else "",
                    t.holding_hours or "",
                    t.profit_pct,
                    t.profit_amount,
                    t.capital_after,
                ])
        return csv_path

    # ------------------------------------------------------------------
    # State machine — BTC swing-detection model
    # ------------------------------------------------------------------

    def _run_btc_state_machine(self) -> None:
        """BTC model: searching → cooling → consolidating → monitoring → searching.

        Level is determined by real-time 24h swing detection.
        After a trade signal, returns to 'searching' (no cooling period).
        """
        candles = self._candles_1h
        n = len(candles)

        state = "searching"
        last_swing_level: Optional[str] = None
        cooling_start_idx: Optional[int] = None
        base_price: Optional[float] = None
        base_idx: Optional[int] = None

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
            disable=not self.verbose,
        ) as progress:
            task = progress.add_task("Processing candles...", total=n)

            for idx in range(n):
                c = candles[idx]
                current_price = c.close

                # ── State: searching ──────────────────────────────────
                if state == "searching":
                    if idx < 24:
                        progress.advance(task)
                        continue

                    window = candles[idx - 24: idx + 1]
                    daily_amp = self._get_daily_amp(self._symbol, c.open_time)
                    result = self.strategy.detect_swing_completion(window, daily_amp)

                    if result:
                        level_key, direction, swing_pct = result
                        if self.verbose:
                            lv = self.strategy.level_map[level_key]
                            self.console.print(
                                f"  [yellow]🔔 {lv.name}波动完成[/yellow] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"振幅:{swing_pct:.1f}%  方向:{direction}"
                            )
                        last_swing_level = level_key
                        cooling_start_idx = idx
                        state = "cooling"

                # ── State: cooling ────────────────────────────────────
                elif state == "cooling":
                    if idx - cooling_start_idx >= self.config.cooling_period_hours:
                        state = "consolidating"

                # ── State: consolidating ──────────────────────────────
                elif state == "consolidating":
                    recent = candles[max(0, idx - self.config.consolidation_hours + 1): idx + 1]
                    if self.strategy.check_consolidation(recent):
                        base_price = current_price
                        base_idx = idx
                        if self.verbose:
                            lv = self.strategy.level_map[last_swing_level]
                            self.console.print(
                                f"  [blue]📍 基准价[/blue] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${base_price:,.2f}  级别:{lv.name}"
                            )
                        state = "monitoring"

                # ── State: monitoring ─────────────────────────────────
                elif state == "monitoring":
                    hours_since_base = idx - base_idx
                    change_pct = self.strategy.breakout_pct(current_price, base_price)
                    lv = self.strategy.level_map[last_swing_level]

                    has_open = any(
                        t.status == "filled" and t.result == "pending"
                        for t in self._trades
                    )

                    if not has_open and self.strategy.should_enter_long(change_pct, last_swing_level):
                        tp, sl = self.strategy.calculate_tp_sl(current_price, "long", last_swing_level)
                        self._trades.append(AmplitudeTrade(
                            entry_time=c.open_time,
                            entry_price=current_price,
                            base_price=base_price,
                            direction="long",
                            level=last_swing_level,
                            target_pct=lv.target,
                            target_price=tp,
                            leverage=lv.leverage,
                        ))
                        if self.verbose:
                            self.console.print(
                                f"  [green]🚀 向上突破[/green] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${current_price:,.0f}  +{change_pct:.2f}%"
                            )
                        state = "searching"
                        base_price = None

                    elif not has_open and self.strategy.should_enter_short(change_pct, last_swing_level):
                        tp, sl = self.strategy.calculate_tp_sl(current_price, "short", last_swing_level)
                        self._trades.append(AmplitudeTrade(
                            entry_time=c.open_time,
                            entry_price=current_price,
                            base_price=base_price,
                            direction="short",
                            level=last_swing_level,
                            target_pct=lv.target,
                            target_price=tp,
                            leverage=lv.leverage,
                        ))
                        if self.verbose:
                            self.console.print(
                                f"  [red]🔻 向下突破[/red] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${current_price:,.0f}  {change_pct:.2f}%"
                            )
                        state = "searching"
                        base_price = None

                    elif hours_since_base > self.config.cycle_days * 24:
                        state = "searching"
                        base_price = None

                progress.advance(task)

        if self.verbose:
            self.console.print(
                f"\n[dim]State machine complete. {len(self._trades)} signals generated.[/dim]"
            )

    # ------------------------------------------------------------------
    # State machine — Weekly model (ETH / SOL / any weekly-model coin)
    # ------------------------------------------------------------------

    def _run_weekly_state_machine(self) -> None:
        """Weekly model: ready → consolidating → monitoring → cooling → ready.

        Level is determined by the previous 7-day high/low amplitude.
        Mirrors the standalone ETH/SOL backtest scripts exactly.
        """
        candles = self._candles_1h
        n = len(candles)

        # Determine initial level from the first candle's date
        initial_level = self._get_weekly_level(self._symbol, candles[0].open_time) if candles else "micro"
        if self.verbose:
            lv0 = self.strategy.level_map[initial_level]
            self.console.print(f"  [yellow]📅 初始级别[/yellow] {lv0.name}")

        state = "ready"
        current_level_key: str = initial_level
        cooling_start_idx: Optional[int] = None
        base_price: Optional[float] = None
        base_idx: Optional[int] = None

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
            disable=not self.verbose,
        ) as progress:
            task = progress.add_task("Processing candles...", total=n)

            for idx in range(n):
                c = candles[idx]
                current_price = c.close

                # ── State: ready ──────────────────────────────────────
                # Matches standalone: print level, immediately go to consolidating.
                # current_level_key is already set (initial or updated after cooling).
                # NOTE: uses if/elif chain — consolidation NOT checked on same candle.
                if state == "ready":
                    if self.verbose:
                        lv = self.strategy.level_map[current_level_key]
                        self.console.print(
                            f"  [yellow]📅 新交易周期[/yellow] "
                            f"{c.open_time.strftime('%m-%d %H:%M')}  "
                            f"级别:{lv.name}  "
                            f"确认:{lv.confirm}%  止盈:{lv.target}%  杠杆:{lv.leverage}x"
                        )
                    state = "consolidating"

                # ── State: consolidating ──────────────────────────────
                elif state == "consolidating":
                    recent = candles[max(0, idx - self.config.consolidation_hours + 1): idx + 1]
                    if self.strategy.check_consolidation(recent):
                        base_price = current_price
                        base_idx = idx
                        if self.verbose:
                            lv = self.strategy.level_map[current_level_key]
                            self.console.print(
                                f"  [blue]📍 基准价[/blue] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${base_price:,.2f}  级别:{lv.name}"
                            )
                        state = "monitoring"

                # ── State: monitoring ─────────────────────────────────
                elif state == "monitoring":
                    hours_since_base = idx - base_idx
                    change_pct = self.strategy.breakout_pct(current_price, base_price)
                    lv = self.strategy.level_map[current_level_key]

                    has_open = any(
                        t.status == "filled" and t.result == "pending"
                        for t in self._trades
                    )

                    if not has_open and self.strategy.should_enter_long(change_pct, current_level_key):
                        tp, sl = self.strategy.calculate_tp_sl(current_price, "long", current_level_key)
                        self._trades.append(AmplitudeTrade(
                            entry_time=c.open_time,
                            entry_price=current_price,
                            base_price=base_price,
                            direction="long",
                            level=current_level_key,
                            target_pct=lv.target,
                            target_price=tp,
                            leverage=lv.leverage,
                        ))
                        if self.verbose:
                            self.console.print(
                                f"  [green]🚀 向上突破[/green] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${current_price:,.0f}  +{change_pct:.2f}%"
                            )
                        cooling_start_idx = idx
                        state = "cooling"
                        base_price = None

                    elif not has_open and self.strategy.should_enter_short(change_pct, current_level_key):
                        tp, sl = self.strategy.calculate_tp_sl(current_price, "short", current_level_key)
                        self._trades.append(AmplitudeTrade(
                            entry_time=c.open_time,
                            entry_price=current_price,
                            base_price=base_price,
                            direction="short",
                            level=current_level_key,
                            target_pct=lv.target,
                            target_price=tp,
                            leverage=lv.leverage,
                        ))
                        if self.verbose:
                            self.console.print(
                                f"  [red]🔻 向下突破[/red] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"${current_price:,.0f}  {change_pct:.2f}%"
                            )
                        cooling_start_idx = idx
                        state = "cooling"
                        base_price = None

                    elif hours_since_base > self.config.cycle_days * 24:
                        # Timeout — go to cooling, recalculate level after cooldown
                        if self.verbose:
                            self.console.print(
                                f"  [dim]⏰ 监控超时，进入冷却[/dim] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}"
                            )
                        cooling_start_idx = idx
                        state = "cooling"
                        base_price = None

                # ── State: cooling ────────────────────────────────────
                elif state == "cooling":
                    if idx - cooling_start_idx >= self.config.cooling_period_hours:
                        # Recalculate weekly level — always returns a valid key
                        current_level_key = self._get_weekly_level(self._symbol, c.open_time)
                        if self.verbose:
                            lv = self.strategy.level_map[current_level_key]
                            self.console.print(
                                f"  [yellow]🔄 冷却结束[/yellow] "
                                f"{c.open_time.strftime('%m-%d %H:%M')}  "
                                f"新级别:{lv.name}"
                            )
                        state = "ready"

                progress.advance(task)

        if self.verbose:
            self.console.print(
                f"\n[dim]State machine complete. {len(self._trades)} signals generated.[/dim]"
            )

    # ------------------------------------------------------------------
    # Trade analysis (shared by both models)
    # ------------------------------------------------------------------

    def _analyse_trades(self) -> None:
        """Resolve each trade's result using 5m K-line data (with 1h fallback).

        Entry confirmation:
        1. Try to find the first 5m candle that touches entry_price.
        2. If no 5m data, fall back to 1h candle check (weekly model only).
        3. Cancel if neither confirms entry.

        Capital management (real-trading fidelity):
        - Only one position can be open at a time (enforced by state machine).
        - invest_amount is computed from the capital at the moment the signal
          was generated, NOT from capital updated by later trades.
        - Specifically: capital at signal time = initial_capital + sum of
          profit_amount of all trades that EXITED before this trade's entry.
        """
        # Pre-pass: resolve all trades in chronological order so we can
        # compute the correct capital snapshot at each entry time.
        # We do two passes:
        #   Pass 1 — determine filled_time / exit_time for every trade.
        #   Pass 2 — recompute invest_amount using capital-at-entry-time.

        # ── Pass 1: resolve entry/exit for each trade ──────────────────
        resolved: list[tuple] = []   # (trade, filled_time, exit_time, result_str)

        for trade in self._trades:
            if trade.result == "cancelled":
                resolved.append((trade, None, None, "cancelled"))
                continue

            lv = self.strategy.level_map[trade.level]

            # Step 1: Find entry via 5m candle
            entry_5m = self._find_5m_entry(
                trade.entry_time, trade.entry_price, trade.direction
            )

            filled_time: Optional[datetime] = None
            if entry_5m is not None:
                filled_time = entry_5m.open_time
            elif self.model == "weekly":
                # Step 2: 1h candle fallback (weekly model only)
                entry_idx_1h = self._find_candle_idx(trade.entry_time)
                if entry_idx_1h is not None:
                    c1h = self._candles_1h[entry_idx_1h]
                    touched = (
                        (trade.direction == "long" and c1h.low <= trade.entry_price) or
                        (trade.direction == "short" and c1h.high >= trade.entry_price)
                    )
                    if touched:
                        filled_time = trade.entry_time

            if filled_time is None:
                trade.status = "cancelled"
                trade.result = "cancelled"
                trade.exit_time = trade.entry_time
                resolved.append((trade, None, None, "cancelled"))
                continue

            trade.status = "filled"
            trade.filled_time = filled_time

            # Compute TP/SL prices
            tp_price, sl_price = self.strategy.calculate_tp_sl(
                trade.entry_price, trade.direction, trade.level
            )
            trade.stop_loss_price = sl_price
            trade.stop_loss_pct = lv.stop_loss_pct

            # Check if entry 5m bar itself hits TP/SL
            if entry_5m is not None:
                result_5m, _ = self.strategy.resolve_5m_priority(
                    [entry_5m], tp_price, sl_price, trade.direction
                )
                if result_5m in ("target", "stop_loss"):
                    resolved.append((trade, filled_time, filled_time, result_5m))
                    continue

            # Scan future 1h candles for TP/SL
            entry_idx = self._find_candle_idx(trade.entry_time)
            if entry_idx is None:
                resolved.append((trade, filled_time, None, "pending"))
                continue

            future = self._candles_1h[entry_idx:]
            result_1h, hit_idx, hit_time = self.strategy.resolve_1h_priority(
                future, tp_price, sl_price, trade.direction
            )

            if result_1h == "same_hour" and hit_idx is not None:
                hour_start = future[hit_idx].open_time
                hour_end = hour_start + timedelta(hours=1)
                candles_5m = self._load_5m_candles(self._symbol, hour_start, hour_end)
                result_5m2, exit_time_5m = self.strategy.resolve_5m_priority(
                    candles_5m, tp_price, sl_price, trade.direction
                )
                if result_5m2:
                    result_1h = result_5m2
                    hit_time = exit_time_5m or hour_start
                else:
                    result_1h = "stop_loss"
                    hit_time = hour_start

            if result_1h in ("target", "stop_loss"):
                resolved.append((trade, filled_time, hit_time, result_1h))
            else:
                resolved.append((trade, filled_time, None, "pending"))

        # ── Pass 2: apply results with time-correct capital ────────────
        # Build a list of (exit_time, profit_amount) for completed trades,
        # so we can compute capital at any point in time.
        #
        # Real-trading rule: capital available at trade entry =
        #   initial_capital + profits from all trades that EXITED before
        #   this trade's entry_time.
        #
        # This prevents double-counting capital from concurrent positions.

        self._capital = self.config.initial_capital

        # Collect (exit_time, profit) for completed trades.
        # Used to compute capital-at-entry for each subsequent trade.
        completed_exits: list[tuple[datetime, float]] = []  # (exit_time, profit)

        # Track the exit_time of the currently-open position (None if no open position).
        # Real-trading rule: only ONE position can be open at a time.
        # If a signal fires while a position is still open, it is cancelled.
        current_open_exit: Optional[datetime] = None

        for trade, filled_time, exit_time, result_str in resolved:
            if result_str == "cancelled":
                continue

            lv = self.strategy.level_map[trade.level]

            # ── Single-position enforcement ────────────────────────────
            # If the previous position hasn't exited yet when this signal fires,
            # cancel this trade (mirrors real trading: can't open a new position
            # while one is already open).
            if current_open_exit is not None and trade.entry_time < current_open_exit:
                trade.status = "cancelled"
                trade.result = "cancelled"
                trade.exit_time = trade.entry_time
                continue

            # ── Capital at entry time ──────────────────────────────────
            # = initial_capital + profits of all trades that exited before
            #   this trade's entry_time (i.e., capital that has been realised).
            capital_at_entry = self.config.initial_capital + sum(
                profit for xt, profit in completed_exits
                if xt <= trade.entry_time
            )

            invest = self.strategy.invest_amount(capital_at_entry, trade.level)
            trade.invest_amount = invest
            trade.position_size = invest * lv.leverage

            if result_str in ("target", "stop_loss"):
                profit = self.strategy.calculate_profit(invest, result_str, trade.level)
                holding = 0
                if exit_time and trade.entry_time:
                    holding = int((exit_time - trade.entry_time).total_seconds() / 3600)
                self._apply_result(trade, result_str, exit_time, holding, invest, lv)
                completed_exits.append((exit_time, profit))
                current_open_exit = exit_time   # position closed
            else:
                # pending — position still open at end of backtest window
                trade.result = "pending"
                trade.capital_after = capital_at_entry
                current_open_exit = None  # treat as open indefinitely

        # Final capital = initial + all realised profits
        self._capital = self.config.initial_capital + sum(
            profit for _, profit in completed_exits
        )

    def _apply_result(
        self,
        trade: AmplitudeTrade,
        result: str,
        exit_time: Optional[datetime],
        holding_hours: int,
        invest: float,
        lv,
    ) -> None:
        profit = self.strategy.calculate_profit(invest, result, trade.level)
        self._capital += profit

        if result == "target":
            trade.result = "success"
            trade.profit_pct = lv.target * lv.leverage
            trade.exit_price = trade.target_price
        else:
            trade.result = "failed"
            trade.profit_pct = -(lv.stop_loss_pct * lv.leverage)
            trade.exit_price = trade.stop_loss_price

        trade.exit_time = exit_time
        trade.holding_hours = holding_hours
        trade.profit_amount = profit
        trade.capital_after = self._capital

        self._equity_curve.append((exit_time or trade.entry_time, self._capital))

    def _cancel_earlier_pending(
        self,
        before_time: datetime,
        exclude: Optional[AmplitudeTrade] = None,
    ) -> int:
        count = 0
        for t in self._trades:
            if t is exclude:
                continue
            if t.result == "pending" and t.entry_time <= before_time:
                t.status = "cancelled"
                t.result = "cancelled"
                t.exit_time = before_time
                count += 1
        return count

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------

    def _calculate_metrics(self, start: datetime, end: datetime) -> AmplitudeMetrics:
        active = [t for t in self._trades if t.result != "cancelled"]
        cancelled = [t for t in self._trades if t.result == "cancelled"]
        wins = [t for t in active if t.result == "success"]
        losses = [t for t in active if t.result == "failed"]

        total_profit = self._capital - self.config.initial_capital
        total_return = total_profit / self.config.initial_capital * 100

        # Max drawdown
        max_dd = 0.0
        if self._equity_curve:
            peak = self.config.initial_capital
            for _, eq in self._equity_curve:
                if eq > peak:
                    peak = eq
                dd = (peak - eq) / peak * 100 if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd

        avg_hold = (
            sum(t.holding_hours or 0 for t in active) / len(active)
            if active else 0.0
        )
        win_rate = len(wins) / len(active) if active else 0.0

        level_stats: dict = {}
        for lv in self.strategy.levels:
            lv_trades = [t for t in active if t.level == lv.key]
            if lv_trades:
                level_stats[lv.key] = {
                    "trades": len(lv_trades),
                    "wins": sum(1 for t in lv_trades if t.result == "success"),
                    "profit": sum(t.profit_amount for t in lv_trades),
                }

        return AmplitudeMetrics(
            total_signals=len(self._trades),
            active_trades=len(active),
            winning_trades=len(wins),
            losing_trades=len(losses),
            cancelled_trades=len(cancelled),
            win_rate=win_rate,
            initial_capital=self.config.initial_capital,
            final_capital=self._capital,
            total_profit=total_profit,
            total_return_pct=total_return,
            max_drawdown_pct=max_dd,
            avg_holding_hours=avg_hold,
            execution_time=self._last_run_duration,
            level_stats=level_stats,
        )

    # ------------------------------------------------------------------
    # Data access (raw SQL, no pandas)
    # ------------------------------------------------------------------

    def _load_1h_candles(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[Candle]:
        table = f"K1h{symbol.upper()}"
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT open_time, open, high, low, close, volume '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time <= %s '
                    f'ORDER BY open_time',
                    [start_ms, end_ms],
                )
                rows = cur.fetchall()
            return [
                Candle(
                    open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                    volume=float(r[5]) if r[5] is not None else 0.0,
                )
                for r in rows
            ]
        except Exception as e:
            self.console.print(f"[red]Error loading 1h candles: {e}[/red]")
            return []

    def _load_5m_candles(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[Candle]:
        table = f"K5m{symbol.upper()}"
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT open_time, open, high, low, close '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time <= %s '
                    f'ORDER BY open_time',
                    [start_ms, end_ms],
                )
                rows = cur.fetchall()
            return [
                Candle(
                    open_time=datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc),
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                )
                for r in rows
            ]
        except Exception:
            return []

    def _get_daily_amp(self, symbol: str, dt: datetime) -> Optional[float]:
        """Get the daily candle amplitude (%) for the date containing dt. BTC model only."""
        table = f"K1d{symbol.upper()}"
        day_start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        day_start_ms = int(day_start.timestamp() * 1000)
        day_end_ms = day_start_ms + 86_400_000
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT (high - low) / low * 100 '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time < %s '
                    f'LIMIT 1',
                    [day_start_ms, day_end_ms],
                )
                row = cur.fetchone()
            return float(row[0]) if row and row[0] is not None else None
        except Exception:
            return None

    def _get_weekly_level(self, symbol: str, dt: datetime) -> str:
        """Query previous 7-day high/low and return the matching amplitude level key.

        Always returns a valid level key — falls back to 'micro' if no DB data.
        Weekly model only.
        """
        table = f"K1d{symbol.upper()}"
        end_ms = int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        start_ms = end_ms - self.config.weekly_lookback_days * 86_400_000
        try:
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT MAX(high), MIN(low) '
                    f'FROM "{table}" '
                    f'WHERE open_time >= %s AND open_time < %s',
                    [start_ms, end_ms],
                )
                row = cur.fetchone()
            if row and row[0] is not None and row[1] is not None:
                weekly_high = float(row[0])
                weekly_low = float(row[1])
                return self.strategy.determine_weekly_level(weekly_high, weekly_low)
        except Exception:
            pass
        return "micro"

    def _find_5m_entry(
        self, entry_hour: datetime, entry_price: float, direction: str
    ) -> Optional[Candle]:
        """Find the first 5m candle within entry_hour that touches entry_price."""
        hour_end = entry_hour + timedelta(hours=1)
        candles_5m = self._load_5m_candles(self._symbol, entry_hour, hour_end)
        for c in candles_5m:
            if direction == "long" and c.high >= entry_price:
                return c
            if direction == "short" and c.low <= entry_price:
                return c
        return None

    def _find_candle_idx(self, dt: datetime) -> Optional[int]:
        """Binary-search for the 1h candle index at or after dt."""
        target_ms = int(dt.timestamp() * 1000)
        for i, c in enumerate(self._candles_1h):
            if int(c.open_time.timestamp() * 1000) >= target_ms:
                return i
        return None


# ---------------------------------------------------------------------------
# Convenience factory functions
# ---------------------------------------------------------------------------

def make_btc_engine(
    config: Optional[AmplitudeEngineConfig] = None,
    verbose: bool = True,
) -> AmplitudeEngine:
    """Create a BTC swing-detection engine with default BTC parameters."""
    cfg = config or AmplitudeEngineConfig(consolidation_threshold=1.3)
    strategy = BTCAmplitudeStrategy(
        amplitude_levels=DEFAULT_AMPLITUDE_LEVELS,
        cooling_period_hours=cfg.cooling_period_hours,
        consolidation_hours=cfg.consolidation_hours,
        consolidation_threshold=cfg.consolidation_threshold,
        cycle_days=cfg.cycle_days,
    )
    return AmplitudeEngine(cfg, strategy, model="btc", verbose=verbose)


def make_eth_engine(
    config: Optional[AmplitudeEngineConfig] = None,
    verbose: bool = True,
) -> AmplitudeEngine:
    """Create an ETH weekly-model engine with default ETH parameters."""
    cfg = config or AmplitudeEngineConfig(consolidation_threshold=1.5)
    strategy = ETHAmplitudeStrategy(
        amplitude_levels=ETH_AMPLITUDE_LEVELS,
        cooling_period_hours=cfg.cooling_period_hours,
        consolidation_hours=cfg.consolidation_hours,
        consolidation_threshold=cfg.consolidation_threshold,
        cycle_days=cfg.cycle_days,
        weekly_lookback_days=cfg.weekly_lookback_days,
    )
    return AmplitudeEngine(cfg, strategy, model="weekly", verbose=verbose)
