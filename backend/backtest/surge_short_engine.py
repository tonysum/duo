"""Signal-driven backtest engine (V1/V2 unified) — parameterized for precision, TP/SL, risk, modes.

Supports:
- 1h/5m K-line precision
- V1/V2 TP/SL, early-stop, observing, virtual tracking
- Advanced risk filters (V2)
- Parameterized report fields
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import polars as pl
from rich.console import Console

# Configure logging
logger = logging.getLogger(__name__)
from rich.progress import (
	Progress,
	SpinnerColumn,
	BarColumn,
	TextColumn,
	TaskProgressColumn,
)
from rich.table import Table

from backend.core.models import (
	OHLCV,
	Timeframe,
	Signal,
	SignalType,
	Position,
	PositionSide,
	Portfolio,
	Trade,
)
from backend.core.time_utils import format_date, from_timestamp_ms
from backend.data.postgres import PostgresConfig, get_postgres_db
from backend.scanners.surge import SurgeScanner, SurgeSignal as ScannerSignal
from backend.strategies.surge_short_v2 import (
	SurgeShortV2Strategy,
	SurgeSignalV2,
	SurgePositionV2,
	CoinStrength,
	PositionStatus,
)
from backend.backtest.risk_filters import RiskFilters, RiskFilterConfig
from backend.backtest.report import BacktestReporter, BacktestReportData, TradeDetail


# ======================================================================
# Data Classes
# ======================================================================

@dataclass
class SignalEngineMetrics:
	"""Performance metrics returned by a backtest run."""
	total_trades: int
	winning_trades: int
	losing_trades: int
	win_rate: float
	total_pnl: Decimal
	total_return: float
	max_drawdown: float
	profit_factor: float
	avg_trade_pnl: Decimal
	avg_win: Decimal
	avg_loss: Decimal
	best_trade: Decimal
	worst_trade: Decimal
	avg_hold_hours: float
	initial_capital: Decimal
	final_capital: Decimal
	start_date: datetime
	end_date: datetime
	execution_time: float = 0.0


@dataclass
class SurgeShortEngineConfig:
	"""Unified config for V1/V2 surge short backtest engine."""
	mode: str = "v2"  # "v1" or "v2"

	# Capital & sizing
	initial_capital: Decimal = Decimal("10000")
	leverage: int = 4
	position_size_pct: Decimal = Decimal("0.05")
	max_positions: int = 20
	max_entries_per_day: int = 10
	max_position_value_ratio: float = 0.20
	min_capital_ratio: float = 0.10
	commission_rate: Decimal = Decimal("0.0004")

	# Date range
	start_date: Optional[datetime] = None
	end_date: Optional[datetime] = None

	# Take-profit tiers (percentage values, e.g. 33 = 33%)
	strong_tp_pct: float = 33.0
	medium_tp_pct: float = 21.0
	weak_tp_pct: float = 10.0

	# Stop loss (percentage, e.g. 18 = 18%)
	stop_loss_pct: float = 18.0

	# Hold time
	max_hold_hours: int = 72

	# Signal scanner
	surge_threshold: float = 10.0
	surge_max_multiple: float = 300.0

	# V2: early-stop
	enable_2h_early_stop: bool = False
	early_stop_2h_threshold: float = 0.05
	enable_12h_early_stop: bool = True
	early_stop_12h_threshold: float = 0.037

	# V2: weak-24h / observing
	enable_weak_24h_exit: bool = False
	weak_24h_threshold: float = -0.02

	# V2: max-gain exit
	enable_max_gain_24h_exit: bool = False
	max_gain_24h_threshold: float = 0.15

	# V2: strength evaluation thresholds
	strength_eval_2h_growth: float = 0.055
	strength_eval_2h_ratio: float = 0.60
	strength_eval_12h_growth: float = 0.075
	strength_eval_12h_ratio: float = 0.60

	# Risk filters
	enable_risk_filters: bool = True
	risk_filter_config: Optional[RiskFilterConfig] = None

	# Cache
	use_signal_cache: bool = True


@dataclass
class PositionState:
	"""Position state for V1 engine."""
	symbol: str
	side: PositionSide
	entry_price: Decimal
	entry_time: datetime
	size: Decimal
	margin: Decimal
	leverage: int
	signal: ScannerSignal
	signal_price: Decimal
	signal_time: datetime
	tp_pct: Decimal  # as fraction, e.g. 0.33
	max_price: Decimal
	min_price: Decimal

	# Dynamic TP
	strength: str = "strong"
	evaluated_2h: bool = False
	evaluated_12h: bool = False

	def stop_loss_price(self, sl_pct: float) -> Decimal:
		"""Stop-loss price for a SHORT position (price goes UP)."""
		return self.entry_price * (1 + Decimal(str(sl_pct)) / 100)

	def take_profit_price(self) -> Decimal:
		"""Take-profit price for a SHORT position (price goes DOWN)."""
		return self.entry_price * (1 - self.tp_pct)


@dataclass
class PositionStateV2:
	"""Position state for V2 engine (extended)."""
	symbol: str
	side: PositionSide
	entry_price: Decimal
	entry_time: datetime
	size: Decimal
	margin: Decimal
	leverage: int
	signal: ScannerSignal
	signal_price: Decimal
	signal_time: datetime
	tp_pct: float  # percentage, e.g. 33.0
	max_price: Decimal
	min_price: Decimal

	# Dynamic TP
	strength: CoinStrength = CoinStrength.STRONG
	evaluated_2h: bool = False
	evaluated_12h: bool = False

	# Early stop tracking
	checked_2h_early_stop: bool = False
	checked_12h_early_stop: bool = False

	# Position status
	status: PositionStatus = PositionStatus.NORMAL

	# Observing mode
	observing_since: Optional[datetime] = None
	observing_entry_price: Optional[Decimal] = None
	weak_24h_pnl: Optional[Decimal] = None
	capital_already_returned: bool = False

	# Virtual tracking
	is_virtual_tracking: bool = False
	virtual_entry_price: Optional[Decimal] = None

	# Risk data (for reporting)
	intraday_buy_ratio: float = 0.0
	intraday_sell_ratio: float = 0.0
	buy_acceleration: float = 0.0
	entry_premium: Optional[float] = None

	def stop_loss_price(self, sl_pct: float) -> Decimal:
		"""Stop-loss price for a SHORT position (price goes UP)."""
		return self.entry_price * (1 + Decimal(str(sl_pct)) / 100)

	def take_profit_price(self) -> Decimal:
		"""Take-profit price for a SHORT position (price goes DOWN)."""
		return self.entry_price * (1 - Decimal(str(self.tp_pct)) / 100)


@dataclass
class TradeRecord:
	"""Trade record for V1 engine."""
	symbol: str
	side: str
	signal_time: datetime
	signal_price: Decimal
	entry_time: datetime
	exit_time: datetime
	entry_price: Decimal
	exit_price: Decimal
	size: Decimal
	pnl: Decimal
	pnl_pct: Decimal
	exit_reason: str
	hold_hours: float
	signal_surge_ratio: float
	coin_strength: str


@dataclass
class TradeRecordV2:
	"""Trade record for V2 engine (extended)."""
	symbol: str
	side: str
	signal_time: datetime
	signal_price: Decimal
	entry_time: datetime
	exit_time: datetime
	entry_price: Decimal
	exit_price: Decimal
	size: Decimal
	pnl: Decimal
	pnl_pct: Decimal
	exit_reason: str
	hold_hours: float
	signal_surge_ratio: float
	coin_strength: str
	status_at_exit: str
	tp_pct_used: float
	intraday_buy_ratio: float = 0.0
	intraday_sell_ratio: float = 0.0
	buy_acceleration: float = 0.0
	entry_premium: Optional[float] = None


# ======================================================================
# Surge Short Engine (Unified V1/V2)
# ======================================================================

class SurgeShortEngine:
	"""Unified surge short backtest engine supporting V1 and V2 modes."""

	def __init__(
		self,
		config: SurgeShortEngineConfig,
		verbose: bool = True,
	):
		self.config = config
		self.mode = config.mode
		self.verbose = verbose
		self.console = Console()

		# Database
		self._db = get_postgres_db()
		self._db.connect()

		# Risk filters
		self.risk_filters: Optional[RiskFilters] = None
		if config.enable_risk_filters:
			rf_config = config.risk_filter_config or RiskFilterConfig()
			self.risk_filters = RiskFilters(conn=self._db.conn, config=rf_config)

		# Scanner
		self.scanner = SurgeScanner(
			threshold=config.surge_threshold,
			max_multiple=config.surge_max_multiple,
		)

		# State
		self._capital = config.initial_capital
		self._positions: dict[str, PositionState | PositionStateV2] = {}
		self._trades: list[TradeRecord | TradeRecordV2] = []
		self._equity_curve: list[tuple[datetime, Decimal]] = []
		self._entries_today: int = 0
		self._current_date: Optional[datetime] = None
		self._filtered_signals: list[dict] = []
		self._daily_capital: list[tuple[str, Decimal]] = []
		self._pending_virtual_compensations: int = 0
		self._signal_pool: list[ScannerSignal] = []
		self._last_run_duration: float = 0.0

	# ------------------------------------------------------------------
	# Public API
	# ------------------------------------------------------------------

	def run(self) -> SignalEngineMetrics:
		"""Run the unified backtest."""
		self._start_perf_time = time.perf_counter()
		start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
		end = self.config.end_date or datetime(2026, 1, 20, tzinfo=timezone.utc)

		if self.verbose:
			self.console.print(f"\n[bold cyan]Surge Short Engine ({self.mode.upper()}) Backtest[/bold cyan]")
			self.console.print(f"Period: {format_date(start)} to {format_date(end)}")
			self.console.print(f"Initial capital: ${self.config.initial_capital:,.2f}")
			self.console.print(f"Leverage: {self.config.leverage}x")
			self.console.print(f"Position size: {self.config.position_size_pct:.1%}")
			self.console.print(f"Max positions: {self.config.max_positions}")
			self.console.print(f"TP: {self.config.strong_tp_pct}/{self.config.medium_tp_pct}/{self.config.weak_tp_pct}%")
			self.console.print(f"SL: {self.config.stop_loss_pct}%")
			if self.mode == "v2":
				self.console.print(f"12h early stop: {'ON' if self.config.enable_12h_early_stop else 'OFF'}")
			self.console.print()

		current_day = start.replace(hour=0, minute=0, second=0, microsecond=0)
		total_days = (end - start).days + 1

		with Progress(
			SpinnerColumn(),
			TextColumn("[progress.description]{task.description}"),
			BarColumn(),
			TaskProgressColumn(),
			console=self.console,
			disable=not self.verbose,
		) as progress:
			task = progress.add_task("Processing days...", total=total_days)
			while current_day <= end:
				self._process_day(current_day, progress, task)
				current_day += timedelta(days=1)
				progress.advance(task)

		# Close remaining
		self._close_all_positions(end, "backtest_end")
		self._last_run_duration = time.perf_counter() - self._start_perf_time
		return self._calculate_metrics()

	# ------------------------------------------------------------------
	# Day Processing
	# ------------------------------------------------------------------

	def _process_day(self, day: datetime, progress: Progress, task) -> None:
		if self._current_date is None or day.date() != self._current_date.date():
			self._current_date = day
			self._entries_today = 0
			self._daily_capital.append((day.strftime("%Y-%m-%d"), self._capital))

		# Capital protection
		if self._capital < self.config.initial_capital * Decimal(str(self.config.min_capital_ratio)):
			progress.update(task, description=f"Day {day.strftime('%Y-%m-%d')}: capital exhausted")
			return

		date_str = day.strftime("%Y-%m-%d")
		
		# Try to load from cache
		signals = None
		if self.config.use_signal_cache:
			signals = self._load_signals_from_cache(date_str)
			if signals:
				progress.update(task, description=f"Day {date_str}: {len(signals)} signals (cached)")
		
		if signals is None:
			scan_result = self.scanner.scan_date(date_str)
			signals = scan_result.signals
			if self.config.use_signal_cache:
				self._save_signals_to_cache(date_str, signals)

		# Add new signals to pool
		self._signal_pool.extend(signals)

		progress.update(
			task,
			description=f"Day {date_str}: {len(signals)} signals, {len(self._positions)} pos",
		)

		for hour in range(24):
			current_time = day.replace(hour=hour, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

			# 1. Check existing positions
			self._check_positions(current_time)

			# 2. Try entries for signals confirmed at current_time (signal_date + 1h)
			# Only process signals that were detected 1 hour ago (confirmation time)
			remaining_signals = []
			for sig in self._signal_pool:
				confirmation_time = sig.signal_date + timedelta(hours=1)
				if confirmation_time == current_time:
					self._try_entry(sig, current_time)
				elif confirmation_time > current_time:
					remaining_signals.append(sig)
				# Already passed confirmation time without entry
			self._signal_pool = remaining_signals

			# 3. Equity snapshot
			equity = self._calculate_equity(current_time)
			self._equity_curve.append((current_time, equity))

	# ------------------------------------------------------------------
	# Entry Logic (parameterized)
	# ------------------------------------------------------------------

	def _try_entry(self, signal: ScannerSignal, current_time: datetime) -> None:
		symbol = signal.symbol

		if symbol in self._positions:
			return
		if len(self._positions) >= self.config.max_positions:
			return
		if self._entries_today >= self.config.max_entries_per_day:
			return

		signal_price = Decimal(str(signal.price))

		# Search for entry in the hour following confirmation (no look-ahead)
		if self.mode == "v2":
			entry_time, entry_price = self._find_entry_execution(symbol, current_time, signal_price)
			if entry_time is None:
				# Fallback: entry at market price at confirmation time (next best available)
				entry_time = current_time
				entry_price = self._get_price_5m(symbol, current_time) or self._get_price(symbol, current_time) or signal_price
		else:
			entry_time = current_time
			entry_price = self._get_price(symbol, current_time) or signal_price

		if entry_price is None:
			entry_price = signal_price

		# Entry gain filter (quick check before heavier DB filters)
		if signal_price > 0:
			entry_gain_pct = float((entry_price - signal_price) / signal_price * 100)
		else:
			entry_gain_pct = 0.0

		# Parameterized risk filters
		if self.mode == "v2" and self.risk_filters:
			result = self.risk_filters.check_all(
				symbol=symbol,
				entry_datetime=current_time,
				entry_price=entry_price,
				signal_price=signal_price,
			)
			if not result.should_trade:
				self._filtered_signals.append({
					"symbol": symbol,
					"time": current_time,
					"reason": result.reason,
					"metrics": result.metrics,
				})
				return

		# Position sizing
		margin = self._capital * self.config.position_size_pct
		max_value = self._capital * Decimal(str(self.config.max_position_value_ratio))
		if margin > max_value:
			margin = max_value
		if margin > self._capital:
			return

		size = margin * self.config.leverage / entry_price
		self._capital -= margin

		# Parameterized position state
		if self.mode == "v2":
			position = PositionStateV2(
				symbol=symbol,
				side=PositionSide.SHORT,
				entry_price=entry_price,
				entry_time=entry_time,
				size=size,
				margin=margin,
				leverage=self.config.leverage,
				signal=signal,
				signal_price=signal_price,
				signal_time=signal.signal_date,
				tp_pct=self.config.strong_tp_pct,
				max_price=entry_price,
				min_price=entry_price,
			)
		else:
			position = PositionState(
				symbol=symbol,
				side=PositionSide.SHORT,
				entry_price=entry_price,
				entry_time=entry_time,
				size=size,
				margin=margin,
				leverage=self.config.leverage,
				signal=signal,
				signal_price=signal_price,
				signal_time=signal.signal_date,
				tp_pct=Decimal(str(self.config.strong_tp_pct / 100)),
				max_price=entry_price,
				min_price=entry_price,
			)

		self._positions[symbol] = position
		self._entries_today += 1

		if self.verbose:
			self.console.print(
				f"  [green]ENTRY[/green] {symbol} @ {entry_price:.6f} "
				f"at {entry_time.strftime('%H:%M')} "
				f"(surge: {signal.surge_ratio:.1f}x, "
				f"gain: {entry_gain_pct:+.2f}%)"
			)

	def _find_entry_execution(self, symbol: str, start_time: datetime, target_price: Decimal) -> tuple[Optional[datetime], Optional[Decimal]]:
		"""
		Search for a touch of target_price in the 5m data of the hour starting at start_time.
		"""
		try:
			table = f"K5m{symbol.upper()}"
			start_ts = int(start_time.timestamp() * 1000)
			end_ts = start_ts + 3600 * 1000

			with self._db.conn.cursor() as cur:
				cur.execute(
					f'SELECT open_time, high, low, open FROM "{table}" '
					f"WHERE open_time >= %s AND open_time < %s ORDER BY open_time",
					[start_ts, end_ts],
				)
				rows = cur.fetchall()

			if not rows:
				return None, None

			for ts, high, low, op in rows:
				high_dec, low_dec, op_dec = Decimal(str(high)), Decimal(str(low)), Decimal(str(op))
				if high_dec >= target_price:
					# Entry at target_price or open (if open is already above target)
					exec_price = max(target_price, op_dec)
					return from_timestamp_ms(ts), exec_price

			return None, None
		except Exception:
			return None, None

	# ------------------------------------------------------------------
	# Position Monitoring & Exit Logic (parameterized)
	# ------------------------------------------------------------------
	def _check_positions(self, current_time: datetime) -> None:
		if not self._positions:
			return

		to_close: list[tuple[str, Decimal, datetime, str]] = []
		start_of_hour = current_time - timedelta(hours=1)

		for symbol, pos in list(self._positions.items()):
			# 1. Determine scan range (from entry or start of hour)
			scan_start = max(pos.entry_time, start_of_hour)
			scan_end = current_time

			if scan_start >= scan_end:
				# Position opened at the exact threshold, check it in the next hour
				continue

			# 2. Fetch 5m candles for precision check
			candles = self._get_5m_candles(symbol, scan_start, scan_end)
			exit_found = False

			for candle in candles:
				ts_ms, c_open, c_high, c_low, c_close = candle
				ts_dt = from_timestamp_ms(ts_ms)
				c_open, c_high, c_low, c_close = [Decimal(str(x)) for x in [c_open, c_high, c_low, c_close]]

				# Update price tracking
				if c_high > pos.max_price:
					pos.max_price = c_high
				if c_low < pos.min_price:
					pos.min_price = c_low

				hold_hours = (ts_dt - pos.entry_time).total_seconds() / 3600

				# Update strength/TP
				if self.mode == "v2":
					self._update_dynamic_tp_v2(pos, ts_dt, hold_hours)
				else:
					self._update_dynamic_tp_v1(pos, ts_dt, hold_hours)

				# Check V2 special states (Observing/Virtual)
				if self.mode == "v2" and hasattr(pos, "status") and pos.status == PositionStatus.OBSERVING:
					obs_to_close = []
					self._handle_observing(pos, c_close, ts_dt, hold_hours, obs_to_close)
					if obs_to_close:
						# (symbol, price, reason) -> (symbol, price, time, reason)
						sym, pr, re = obs_to_close[0]
						to_close.append((sym, pr, ts_dt, re))
						exit_found = True
						break
					continue # If state changed to VIRTUAL, still continue to next candle

				# Stop loss (Price goes UP for SHORT)
				sl_price = pos.stop_loss_price(self.config.stop_loss_pct)
				if c_high >= sl_price:
					exec_price = max(sl_price, c_open)
					to_close.append((symbol, exec_price, ts_dt, "stop_loss"))
					exit_found = True
					break

				# Take profit (Price goes DOWN for SHORT)
				tp_price = pos.take_profit_price()
				if c_low <= tp_price:
					exec_price = min(tp_price, c_open)
					to_close.append((symbol, exec_price, ts_dt, "take_profit"))
					exit_found = True
					break

			if exit_found:
				continue

			# 3. Hourly/Fixed Time Checks (at end of current hour)
			final_price_5m = self._get_price_5m(symbol, current_time)
			final_price_1h = self._get_price(symbol, current_time)
			current_price = final_price_5m or final_price_1h or pos.entry_price
			
			hold_hours = (current_time - pos.entry_time).total_seconds() / 3600

			# 24h weak-exit (V2)
			if (
				self.mode == "v2"
				and hasattr(pos, "status")
				and pos.status == PositionStatus.NORMAL
				and self.config.enable_weak_24h_exit
				and 24 <= hold_hours < 25
			):
				return_24h = (current_price - pos.entry_price) / pos.entry_price
				if return_24h < Decimal(str(self.config.weak_24h_threshold)):
					pos.status = PositionStatus.OBSERVING
					pos.observing_since = current_time
					pos.observing_entry_price = pos.entry_price
					pos.weak_24h_pnl = (
						(current_price - pos.entry_price)
						/ pos.entry_price
						* self.config.leverage
						* pos.margin
					)
					if not pos.capital_already_returned:
						self._capital += pos.margin
						pos.capital_already_returned = True
					if self.verbose:
						self.console.print(
							f"  [yellow]OBSERVE[/yellow] {symbol} "
							f"24h return {float(return_24h)*100:.2f}%"
						)
					continue

			# Max hold time
			if hold_hours >= self.config.max_hold_hours:
				to_close.append((symbol, current_price, current_time, "max_hold_time"))
				continue

			# Early stops (2h/12h) - these already use internal 5m checks
			if (
				self.mode == "v2"
				and self.config.enable_2h_early_stop
				and not getattr(pos, "checked_2h_early_stop", True)
				and hold_hours >= 2.0
			):
				pos.checked_2h_early_stop = True
				price_5m = self._get_price_5m(symbol, pos.entry_time + timedelta(hours=2))
				if price_5m is not None:
					change = (price_5m - pos.entry_price) / pos.entry_price
					if change > Decimal(str(self.config.early_stop_2h_threshold)):
						to_close.append((symbol, price_5m, pos.entry_time + timedelta(hours=2), "early_stop_loss"))
						continue

			if (
				self.mode == "v2"
				and self.config.enable_12h_early_stop
				and not getattr(pos, "checked_12h_early_stop", True)
				and hold_hours >= 12.0
			):
				pos.checked_12h_early_stop = True
				price_5m = self._get_price_5m(symbol, pos.entry_time + timedelta(hours=12))
				if price_5m is not None:
					change = (price_5m - pos.entry_price) / pos.entry_price
					if change > Decimal(str(self.config.early_stop_12h_threshold)):
						to_close.append((symbol, price_5m, pos.entry_time + timedelta(hours=12), "early_stop_loss_12h"))
						continue

			# 24h max-gain exit (V2)
			if (
				self.mode == "v2"
				and self.config.enable_max_gain_24h_exit
				and 24 <= hold_hours < 25
				and getattr(pos, "status", None) == PositionStatus.NORMAL
			):
				gain = (current_price - pos.entry_price) / pos.entry_price
				if gain > Decimal(str(self.config.max_gain_24h_threshold)):
					to_close.append((symbol, current_price, current_time, "max_gain_24h_exit"))
					continue

		# 4. Final Execution of closes
		for symbol, exit_price, exit_time, reason in to_close:
			if symbol in self._positions:
				self._close_position(symbol, exit_price, exit_time, reason)

	def _get_5m_candles(self, symbol: str, start: datetime, end: datetime) -> list:
		"""Fetch 5m K-lines for a specific window."""
		try:
			table = f"K5m{symbol.upper()}"
			start_ts = int(start.timestamp() * 1000)
			end_ts = int(end.timestamp() * 1000)
			with self._db.conn.cursor() as cur:
				cur.execute(
					f'SELECT open_time, open, high, low, close FROM "{table}" '
					f"WHERE open_time >= %s AND open_time < %s ORDER BY open_time",
					[start_ts, end_ts],
				)
				return cur.fetchall()
		except Exception:
			return []

	# ------------------------------------------------------------------
	# Observing Mode Handler (V2)
	# ------------------------------------------------------------------

	def _handle_observing(
		self,
		pos,
		current_price: Decimal,
		current_time: datetime,
		total_hold_hours: float,
		to_close: list,
	) -> None:
		"""Handle a position in observing state."""
		if pos.observing_entry_price is None:
			pos.observing_entry_price = pos.entry_price

		price_change = (current_price - pos.observing_entry_price) / pos.observing_entry_price
		lev_return = price_change * self.config.leverage

		# Total hold timeout
		if total_hold_hours >= self.config.max_hold_hours:
			to_close.append((pos.symbol, current_price, "observing_timeout"))
			return

		# Path A: drops -18% → virtual tracking
		if lev_return <= Decimal("-0.18"):
			pos.status = PositionStatus.VIRTUAL_TRACKING
			pos.is_virtual_tracking = True
			pos.virtual_entry_price = current_price
			self._pending_virtual_compensations += 1
			if self.verbose:
				self.console.print(
					f"  [magenta]VIRTUAL[/magenta] {pos.symbol} "
					f"obs drop {float(lev_return)*100:.1f}%"
				)
			return

		# Path B: gains +11% → take profit
		if lev_return >= Decimal("0.11"):
			to_close.append((pos.symbol, current_price, "observing_take_profit"))
			return

		# Otherwise: keep observing
		if pos.observing_since:
			obs_hours = (current_time - pos.observing_since).total_seconds() / 3600
			if obs_hours >= self.config.max_hold_hours:
				to_close.append((pos.symbol, current_price, "observing_timeout"))

	# ------------------------------------------------------------------
	# Dynamic TP (V1)
	# ------------------------------------------------------------------

	def _update_dynamic_tp_v1(self, pos, current_time, hold_hours):
		# 2h evaluation
		if hold_hours >= 2 and not pos.evaluated_2h:
			pos.evaluated_2h = True
			price_change = (pos.min_price - pos.entry_price) / pos.entry_price
			if price_change > Decimal("-0.015"):
				pos.strength = "medium"
				pos.tp_pct = Decimal(str(self.config.medium_tp_pct / 100))
		# 12h evaluation
		if hold_hours >= 12 and not pos.evaluated_12h:
			pos.evaluated_12h = True
			current_price = self._get_price(pos.symbol, current_time)
			if current_price:
				price_change = (current_price - pos.entry_price) / pos.entry_price
				if price_change > Decimal("0.025"):
					pos.strength = "weak"
					pos.tp_pct = Decimal(str(self.config.weak_tp_pct / 100))

	# ------------------------------------------------------------------
	# Dynamic TP (V2 — uses 5-min data)
	# ------------------------------------------------------------------

	def _update_dynamic_tp_v2(self, pos, current_time, hold_hours):
		# 0–2h: always strong
		if hold_hours < 2.0:
			return
		# 2h evaluation (run once)
		if not pos.evaluated_2h and hold_hours >= 2.0:
			pos.evaluated_2h = True
			pct_drop = self._calc_5m_drop_ratio(
				pos.symbol,
				pos.entry_time,
				pos.entry_time + timedelta(hours=2),
				pos.entry_price,
				self.config.strength_eval_2h_growth,
			)
			if pct_drop is not None and pct_drop >= self.config.strength_eval_2h_ratio:
				pos.strength = CoinStrength.STRONG
				pos.tp_pct = self.config.strong_tp_pct
			else:
				pos.strength = CoinStrength.MEDIUM
				pos.tp_pct = self.config.medium_tp_pct
		# 12h evaluation (run once)
		if not pos.evaluated_12h and hold_hours >= 12.0:
			pos.evaluated_12h = True
			pct_drop = self._calc_5m_drop_ratio(
				pos.symbol,
				pos.entry_time,
				pos.entry_time + timedelta(hours=12),
				pos.entry_price,
				self.config.strength_eval_12h_growth,
			)
			if pct_drop is not None and pct_drop >= self.config.strength_eval_12h_ratio:
				pos.strength = CoinStrength.STRONG
				pos.tp_pct = self.config.strong_tp_pct
			else:
				pos.strength = CoinStrength.WEAK
				pos.tp_pct = self.config.weak_tp_pct

	def _calc_5m_drop_ratio(
		self,
		symbol: str,
		start: datetime,
		end: datetime,
		entry_price: Decimal,
		threshold: float,
	) -> Optional[float]:
		"""Compute fraction of 5m candles whose close dropped > threshold from entry."""
		try:
			table = f"K5m{symbol.upper()}"
			start_ts = int(start.timestamp() * 1000)
			end_ts = int(end.timestamp() * 1000)

			with self._db.conn.cursor() as cur:
				cur.execute(
					f'SELECT close FROM "{table}" '
					f"WHERE open_time >= %s AND open_time < %s ORDER BY open_time",
					[start_ts, end_ts],
				)
				rows = cur.fetchall()

			if not rows or len(rows) < 2:
				return None

			ep = float(entry_price)
			drops = sum(1 for (c,) in rows if (float(c) - ep) / ep < -threshold)
			return drops / len(rows)
		except Exception:
			return None

	# ------------------------------------------------------------------
	# Position Close
	# ------------------------------------------------------------------

	def _close_position(
		self,
		symbol: str,
		exit_price: Decimal,
		exit_time: datetime,
		reason: str,
	) -> None:
		pos = self._positions.pop(symbol, None)
		if pos is None:
			return

		# PnL for SHORT
		pnl = (pos.entry_price - exit_price) * pos.size
		pnl_pct = (pos.entry_price - exit_price) / pos.entry_price * 100

		# Commission
		commission = (pos.entry_price + exit_price) * pos.size * self.config.commission_rate
		pnl -= commission

		# Return margin + PnL (unless capital was returned in observing)
		if hasattr(pos, "capital_already_returned") and pos.capital_already_returned:
			self._capital += pnl
		else:
			self._capital += pos.margin + pnl

		hold_hours = (exit_time - pos.entry_time).total_seconds() / 3600

		if self.mode == "v2":
			trade = TradeRecordV2(
				symbol=symbol,
				side="short",
				signal_time=pos.signal_time,
				signal_price=pos.signal_price,
				entry_time=pos.entry_time,
				exit_time=exit_time,
				entry_price=pos.entry_price,
				exit_price=exit_price,
				size=pos.size,
				pnl=pnl,
				pnl_pct=pnl_pct,
				exit_reason=reason,
				hold_hours=hold_hours,
				signal_surge_ratio=pos.signal.surge_ratio,
				coin_strength=pos.strength.value if isinstance(pos.strength, CoinStrength) else pos.strength,
				status_at_exit=pos.status.value if hasattr(pos, "status") else "normal",
				tp_pct_used=pos.tp_pct if isinstance(pos.tp_pct, float) else float(pos.tp_pct),
				intraday_buy_ratio=getattr(pos, "intraday_buy_ratio", 0.0),
				intraday_sell_ratio=getattr(pos, "intraday_sell_ratio", 0.0),
				buy_acceleration=getattr(pos, "buy_acceleration", 0.0),
				entry_premium=getattr(pos, "entry_premium", None),
			)
		else:
			trade = TradeRecord(
				symbol=symbol,
				side="short",
				signal_time=pos.signal_time,
				signal_price=pos.signal_price,
				entry_time=pos.entry_time,
				exit_time=exit_time,
				entry_price=pos.entry_price,
				exit_price=exit_price,
				size=pos.size,
				pnl=pnl,
				pnl_pct=pnl_pct,
				exit_reason=reason,
				hold_hours=hold_hours,
				signal_surge_ratio=pos.signal.surge_ratio,
				coin_strength=pos.strength if isinstance(pos.strength, str) else pos.strength.value,
			)
		self._trades.append(trade)

		if self.verbose:
			color = "green" if pnl > 0 else "red"
			strength_str = pos.strength.value if isinstance(pos.strength, CoinStrength) else pos.strength
			self.console.print(
				f"  [{color}]EXIT[/{color}] {symbol} @ {exit_price:.6f} "
				f"PnL: ${pnl:+.2f} ({pnl_pct:+.2f}%) [{reason}] "
				f"[{strength_str}]"
			)

	def _close_all_positions(self, exit_time: datetime, reason: str) -> None:
		for symbol in list(self._positions.keys()):
			price = self._get_price_5m(symbol, exit_time)
			if price is None:
				price = self._get_price(symbol, exit_time)
			if price is None:
				price = self._positions[symbol].entry_price
			self._close_position(symbol, price, exit_time, reason)

	# ------------------------------------------------------------------
	# Price Helpers
	# ------------------------------------------------------------------

	def _get_price(self, symbol: str, dt: datetime) -> Optional[Decimal]:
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

	def _get_price_5m(self, symbol: str, dt: datetime) -> Optional[Decimal]:
		try:
			table = f"K5m{symbol.upper()}"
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

	# ------------------------------------------------------------------
	# Equity
	# ------------------------------------------------------------------

	def _calculate_equity(self, current_time: datetime) -> Decimal:
		equity = self._capital
		for pos in self._positions.values():
			price = self._get_price(pos.symbol, current_time)
			if price:
				unrealized = (pos.entry_price - price) * pos.size
				equity += pos.margin + unrealized
			else:
				equity += pos.margin
		return equity

	# ------------------------------------------------------------------
	# Signal Cache Helpers
	# ------------------------------------------------------------------

	def _get_cache_path(self, date_str: str) -> Path:
		"""Return the path to the signal cache file."""
		cache_dir = Path(__file__).resolve().parent.parent.parent / "signals_cache"
		cache_dir.mkdir(parents=True, exist_ok=True)
		# Include threshold in filename to invalidate cache if it changes
		return cache_dir / f"surge_signals_{date_str}_{self.config.surge_threshold}.json"

	def _save_signals_to_cache(self, date_str: str, signals: list[ScannerSignal]) -> None:
		"""Save detected signals to local JSON cache."""
		try:
			cache_path = self._get_cache_path(date_str)
			data = [s.to_dict() for s in signals]
			import json
			with open(cache_path, "w", encoding="utf-8") as f:
				json.dump(data, f, ensure_ascii=False, indent=2)
		except Exception as e:
			logger.warning(f"Failed to save signal cache for {date_str}: {e}")

	def _load_signals_from_cache(self, date_str: str) -> Optional[list[ScannerSignal]]:
		"""Load signals from local JSON cache if it exists."""
		try:
			cache_path = self._get_cache_path(date_str)
			if not cache_path.exists():
				return None
			
			import json
			with open(cache_path, "r", encoding="utf-8") as f:
				data = json.load(f)
			
			signals = []
			for d in data:
				# Convert dict back to ScannerSignal (SurgeSignal)
				# Need to handle date string to datetime
				sig_date = datetime.strptime(d["signal_date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
				signals.append(ScannerSignal(
					symbol=d["symbol"],
					signal_date=sig_date,
					surge_ratio=float(d["buy_surge_ratio"]),
					price=float(d["signal_price"]),
					yesterday_avg_sell_vol=0.0, # Not strictly needed for backtest entry
					hourly_sell_vol=0.0,
					status=d.get("status", "pending"),
					note=d.get("note", "")
				))
			return signals
		except Exception as e:
			logger.warning(f"Failed to load signal cache for {date_str}: {e}")
			return None

	# ------------------------------------------------------------------
	# Metrics
	# ------------------------------------------------------------------

	def _calculate_metrics(self) -> SignalEngineMetrics:
		execution_time = self._last_run_duration
		start = self.config.start_date or datetime.now(timezone.utc)
		end = self.config.end_date or datetime.now(timezone.utc)

		final_equity = self._capital
		for pos in self._positions.values():
			final_equity += pos.margin

		if not self._trades:
			return SignalEngineMetrics(
				total_trades=0, winning_trades=0, losing_trades=0,
				win_rate=0.0, total_pnl=Decimal("0"), total_return=0.0,
				max_drawdown=0.0, profit_factor=0.0,
				avg_trade_pnl=Decimal("0"), avg_win=Decimal("0"),
				avg_loss=Decimal("0"), best_trade=Decimal("0"),
				worst_trade=Decimal("0"), avg_hold_hours=0.0,
				initial_capital=self.config.initial_capital,
				final_capital=final_equity,
				start_date=start, end_date=end,
				execution_time=execution_time,
			)

		winners = [t for t in self._trades if t.pnl > 0]
		losers = [t for t in self._trades if t.pnl <= 0]
		total_pnl = sum((t.pnl for t in self._trades), Decimal("0"))
		gross_profit = sum((t.pnl for t in winners), Decimal("0"))
		gross_loss = abs(sum((t.pnl for t in losers), Decimal("0")))

		# Max drawdown
		max_dd = Decimal("0")
		peak = self.config.initial_capital
		for _, equity in self._equity_curve:
			if equity > peak:
				peak = equity
			dd = (peak - equity) / peak if peak > 0 else Decimal("0")
			if dd > max_dd:
				max_dd = dd

		return SignalEngineMetrics(
			total_trades=len(self._trades),
			winning_trades=len(winners),
			losing_trades=len(losers),
			win_rate=len(winners) / len(self._trades) * 100,
			total_pnl=total_pnl,
			total_return=float(total_pnl / self.config.initial_capital * 100),
			max_drawdown=float(max_dd * 100),
			profit_factor=float(gross_profit / gross_loss) if gross_loss > 0 else 999.0,
			avg_trade_pnl=total_pnl / len(self._trades),
			avg_win=gross_profit / len(winners) if winners else Decimal("0"),
			avg_loss=sum((t.pnl for t in losers), Decimal("0")) / len(losers) if losers else Decimal("0"),
			best_trade=max(t.pnl for t in self._trades),
			worst_trade=min(t.pnl for t in self._trades),
			avg_hold_hours=sum(t.hold_hours for t in self._trades) / len(self._trades),
			initial_capital=self.config.initial_capital,
			final_capital=final_equity,
			start_date=start,
			end_date=end,
			execution_time=execution_time,
		)

	# ------------------------------------------------------------------
	# Display & Reports
	# ------------------------------------------------------------------

	def _format_duration(self, seconds: float) -> str:
		"""Format seconds into a human-readable string."""
		if seconds < 60:
			return f"{seconds:.2f}s"
		h = int(seconds // 3600)
		m = int((seconds % 3600) // 60)
		s = seconds % 60
		if h > 0:
			return f"{h}h {m}m {s:.0f}s"
		return f"{m}m {s:.0f}s"

	def print_summary(self) -> None:
		"""Print backtest summary to console."""
		metrics = self._calculate_metrics()

		self.console.print("\n" + "=" * 60)
		self.console.print(f"[bold cyan]BACKTEST SUMMARY ({self.mode.upper()})[/bold cyan]")
		self.console.print("=" * 60)

		self.console.print(f"\n[bold]Performance[/bold]")
		self.console.print(f"  Initial Capital: ${self.config.initial_capital:,.2f}")
		self.console.print(f"  Final Capital:   ${metrics.final_capital:,.2f}")
		color = "green" if metrics.total_pnl > 0 else "red"
		self.console.print(f"  Total PnL:       [{color}]${metrics.total_pnl:+,.2f}[/{color}]")
		self.console.print(f"  Total Return:    [{color}]{metrics.total_return:+.2f}%[/{color}]")
		self.console.print(f"  Max Drawdown:    [red]{metrics.max_drawdown:.2f}%[/red]")

		self.console.print(f"\n[bold]Trade Statistics[/bold]")
		self.console.print(f"  Total Trades:    {metrics.total_trades}")
		self.console.print(f"  Win Rate:        {metrics.win_rate:.1f}%")
		self.console.print(f"  Profit Factor:   {metrics.profit_factor:.2f}")
		self.console.print(f"  Avg Trade PnL:   ${metrics.avg_trade_pnl:+.2f}")
		self.console.print(f"  Avg Win:         ${metrics.avg_win:+.2f}")
		self.console.print(f"  Avg Loss:        ${metrics.avg_loss:+.2f}")
		self.console.print(f"  Avg Hold Time:   {metrics.avg_hold_hours:.1f}h")

		# Execution Time
		if metrics.execution_time > 0:
			self.console.print(f"\n[bold]Execution Info[/bold]")
			self.console.print(f"  Run Time:        {self._format_duration(metrics.execution_time)}")

		# Exit reasons
		if self._trades:
			self.console.print(f"\n[bold]Exit Reasons[/bold]")
			reasons: dict[str, int] = {}
			for t in self._trades:
				reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
			for reason, count in sorted(reasons.items(), key=lambda x: -x[1]):
				pct = count / len(self._trades) * 100
				self.console.print(f"  {reason}: {count} ({pct:.1f}%)")

		# Strength breakdown
		if self._trades:
			self.console.print(f"\n[bold]Coin Strength at Exit[/bold]")
			for s in ("strong", "medium", "weak"):
				st = [t for t in self._trades if t.coin_strength == s]
				if st:
					wins = len([t for t in st if t.pnl > 0])
					wr = wins / len(st) * 100
					self.console.print(f"  {s}: {len(st)} trades, {wr:.1f}% win rate")

		# Filtered signals
		if self._filtered_signals:
			self.console.print(f"\n[bold]Filtered Signals[/bold]: {len(self._filtered_signals)} blocked")
			rc: dict[str, int] = {}
			for sig in self._filtered_signals:
				r = sig["reason"].split("(")[0].strip()
				rc[r] = rc.get(r, 0) + 1
			for r, c in sorted(rc.items(), key=lambda x: -x[1])[:5]:
				self.console.print(f"  {r}: {c}")

		self.console.print("\n" + "=" * 60)

	def generate_report(self, output_dir: Optional[Path] = None) -> Path:
		"""Generate detailed CSV report."""
		if output_dir is None:
			output_dir = Path(__file__).resolve().parent.parent.parent / "reports"
			output_dir.mkdir(parents=True, exist_ok=True)

		metrics = self._calculate_metrics()

		trade_details: list[TradeDetail] = []
		cumulative_balance = self.config.initial_capital

		for i, t in enumerate(self._trades, 1):
			cumulative_balance += t.pnl
			entry_rise_pct = 0.0
			if t.signal_price and t.signal_price > 0:
				entry_rise_pct = float(
					(t.entry_price - t.signal_price) / t.signal_price * 100
				)

			detail = TradeDetail(
				sequence=i,
				symbol=t.symbol,
				side=t.side,
				signal_time=t.signal_time,
				signal_price=t.signal_price,
				surge_ratio=t.signal_surge_ratio,
				entry_date=t.entry_time.strftime("%Y-%m-%d %H:%M"),
				entry_time=t.entry_time,
				entry_price=t.entry_price,
				entry_rise_pct=entry_rise_pct,
				leverage=self.config.leverage,
				position_size=t.size,
				position_value=t.size * t.entry_price,
				exit_date=t.exit_time.strftime("%Y-%m-%d %H:%M") if t.exit_time else None,
				exit_time=t.exit_time,
				exit_price=t.exit_price,
				exit_reason=t.exit_reason,
				pnl=t.pnl,
				pnl_pct=float(t.pnl_pct) if t.pnl_pct else 0.0,
				cumulative_balance=cumulative_balance,
				strength_2h=t.coin_strength,
				strength_12h=t.coin_strength,
				tp_pct_used=t.tp_pct_used if hasattr(t, "tp_pct_used") else None,
				hold_hours=t.hold_hours,
			)
			trade_details.append(detail)

		high_tp = len([t for t in self._trades if t.exit_reason == "take_profit" and float(t.pnl_pct) > 10])
		normal_tp = len([t for t in self._trades if t.exit_reason == "take_profit" and float(t.pnl_pct) <= 10])
		sl = len([t for t in self._trades if t.exit_reason == "stop_loss"])
		mh = len([t for t in self._trades if t.exit_reason == "max_hold_time"])
		fc = len([t for t in self._trades if t.exit_reason in ("backtest_end", "force_close")])

		report_data = BacktestReportData(
			start_date=metrics.start_date,
			end_date=metrics.end_date,
			initial_capital=metrics.initial_capital,
			final_capital=metrics.final_capital,
			total_trades=metrics.total_trades,
			winning_trades=metrics.winning_trades,
			losing_trades=metrics.losing_trades,
			win_rate=metrics.win_rate,
			total_pnl=metrics.total_pnl,
			total_return_pct=metrics.total_return,
			max_drawdown_pct=metrics.max_drawdown,
			profit_factor=metrics.profit_factor,
			avg_trade_pnl=metrics.avg_trade_pnl,
			avg_win=metrics.avg_win,
			avg_loss=metrics.avg_loss,
			best_trade=metrics.best_trade,
			worst_trade=metrics.worst_trade,
			avg_hold_hours=metrics.avg_hold_hours,
			trades=trade_details,
			high_tp_count=high_tp,
			normal_tp_count=normal_tp,
			stop_loss_count=sl,
			max_hold_count=mh,
			force_close_count=fc,
			execution_time=metrics.execution_time,
		)

		reporter = BacktestReporter(report_data)
		return reporter.generate_full_report(output_dir)
