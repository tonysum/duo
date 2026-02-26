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
from enum import Enum
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

# Note: polars removed — not used in this file (only psycopg2/raw SQL)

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

class CoinStrength(str, Enum):
	"""Coin strength classification for dynamic take-profit."""
	STRONG = "strong"
	MEDIUM = "medium"
	WEAK = "weak"


class PositionStatus(str, Enum):
	"""Position lifecycle status."""
	NORMAL = "normal"
	OBSERVING = "observing"
	VIRTUAL_TRACKING = "virtual_tracking"

from backend.backtest.risk_filters import RiskFilters, RiskFilterConfig
from backend.backtest.report import BacktestReporter, BacktestReportData, TradeDetail
from backend.strategies.signal_strategy import SignalStrategy, EngineContext, EntryDecision, ExitDecision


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
	leverage: int = 3
	position_size_pct: Decimal = Decimal("0.1")
	max_positions: int = 10
	max_entries_per_day: int = 6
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
	surge_max_multiple: float = 14008.0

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

	# Logging
	log_dir: Optional[str] = None  # If set, enables log file generation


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
	strength_2h: str = "strong"   # 2h evaluation result for CSV
	strength_12h: str = "strong"  # 12h evaluation result for CSV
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

	# Consecutive surge (signal + entry hour both >= threshold)
	is_consecutive_surge: bool = False

	# Risk data (for reporting)
	intraday_buy_ratio: float = 0.0
	intraday_sell_ratio: float = 0.0
	buy_acceleration: float = 0.0
	entry_premium: Optional[float] = None

	"""Stop-loss price for a SHORT position (price goes UP)."""
	def stop_loss_price(self, sl_pct: float) -> Decimal:
		return self.entry_price * (1 + Decimal(str(sl_pct)) / 100)

	"""Take-profit price for a SHORT position (price goes DOWN)."""
	def take_profit_price(self) -> Decimal:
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
	strength_2h: str = "strong"
	strength_12h: str = "strong"


# ======================================================================
# Surge Short Engine (Unified V1/V2)
# ======================================================================

class SurgeShortEngine:
	"""Unified surge short backtest engine supporting V1 and V2 modes."""

	def __init__(
		self,
		config: SurgeShortEngineConfig,
		verbose: bool = True,
		strategy: Optional[SignalStrategy] = None,
	):
		print(f"🔍 DEBUG: SurgeShortEngine.__init__ called")
		print(f"🔍 DEBUG: config.log_dir = {config.log_dir}")
		
		self.config = config
		self.mode = config.mode
		self.verbose = verbose
		self.console = Console()
		self.strategy = strategy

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

		# Signal tracking for CSV report generation
		self._signal_records: list[dict] = []
		self._log_file_path: Optional[str] = None

		# Build engine context for strategy delegation
		self._engine_context: Optional[EngineContext] = None

		# Set up logging if log_dir is provided
		print(f"🔍 DEBUG: About to check if config.log_dir exists...")
		if config.log_dir:
			print(f"🔍 DEBUG: Calling _setup_logging with log_dir={config.log_dir}")
			self._setup_logging(config.log_dir)
			print(f"🔍 DEBUG: _setup_logging completed, log_file_path={self._log_file_path}")
		else:
			print(f"🔍 DEBUG: config.log_dir is None/empty, skipping logging setup")

	# ------------------------------------------------------------------
	# Public API
	# ------------------------------------------------------------------

	def _get_engine_context(self) -> EngineContext:
		"""Build (or return cached) engine context for strategy delegation."""
		if self._engine_context is None:
			self._engine_context = EngineContext(
				get_price_1h=self._get_price,
				get_price_5m=self._get_price_5m,
				get_5m_candles=self._get_5m_candles,
				calc_5m_drop_ratio=self._calc_5m_drop_ratio,
				risk_filters=self.risk_filters,
				config=self.config,
			)
		return self._engine_context

	def run(self) -> SignalEngineMetrics:
		"""Run the unified backtest."""
		self._start_perf_time = time.perf_counter()
		start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
		end = self.config.end_date or datetime(2026, 1, 20, tzinfo=timezone.utc)
		
		# 🆕 保存结束日期,用于最后一天不建仓的检查
		self._end_date = end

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

		# Generate signal report if tracking is enabled
		if self._signal_records:
			self.generate_signal_report()

		return self._calculate_metrics()

	# ------------------------------------------------------------------
	# Day Processing
	# ------------------------------------------------------------------

	def _process_day(self, day: datetime, progress: Progress, task) -> None:
		if self._current_date is None or day.date() != self._current_date.date():
			self._current_date = day
			self._entries_today = 0
			self._daily_capital.append((day.strftime("%Y-%m-%d"), self._capital))
			
			# 🆕 每天清空信号池,避免跨天累积
			# 这样允许同一交易对在不同天出现新信号
			self._signal_pool.clear()
			logger.info(f"📅 新的一天 {day.strftime('%Y-%m-%d')}, 信号池已清空")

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


		# Add new signals to pool (dedup: skip symbols already in pool)
		# 注意: 不在这里过滤持仓,因为持仓可能在当天晚些时候平仓
		# 持仓过滤在 _record_signal 中进行,那时时间点是准确的
		existing_symbols = {s.symbol for s in self._signal_pool}
		for sig in signals:
			if sig.symbol not in existing_symbols:
				self._signal_pool.append(sig)
				existing_symbols.add(sig.symbol)

		progress.update(
			task,
			description=f"Day {date_str}: {len(signals)} signals, {len(self._positions)} pos",
		)

		# Phase 1: Hourly position monitoring + collect all confirmed signals
		all_confirmed: list[tuple] = []  # (signal, confirmation_time)
		for hour in range(24):
			current_time = day.replace(hour=hour, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

			# 1. Check existing positions (must remain hourly for correct exit timing)
			self._check_positions(current_time)

			# 2. Collect signals confirmed at this hour (don't process yet)
			remaining_signals = []
			for sig in self._signal_pool:
				confirmation_time = sig.signal_date + timedelta(hours=1)
				if confirmation_time == current_time:
					all_confirmed.append((sig, current_time))
					# Record signal when it's confirmed
					self._record_signal(sig, current_time)
					# 🆕 信号确认后从池中移除,避免重复处理
					# (不添加到 remaining_signals)
				elif confirmation_time > current_time:
					remaining_signals.append(sig)
				# Already passed confirmation time without entry → dropped
			self._signal_pool = remaining_signals

		# Phase 2: Batch-process all confirmed signals sorted by surge_ratio
		# (matches hm1l.py: collect entire day's signals, sort, then pick top-N)
		all_confirmed.sort(key=lambda x: x[0].surge_ratio, reverse=True)
		positions_before = set(self._positions.keys())
		# Same-hour dedup: hm1l.py only allows 1 entry per hour (seen_hours)
		seen_hours: set[datetime] = set()
		for sig, conf_time in all_confirmed:
			entry_hour = conf_time.replace(minute=0, second=0, microsecond=0)
			if entry_hour in seen_hours:
				continue
			prev_count = len(self._positions)
			self._try_entry(sig, conf_time)
			if len(self._positions) > prev_count:
				seen_hours.add(entry_hour)
		new_positions = set(self._positions.keys()) - positions_before

		# Phase 2.5: Same-day exit check for newly entered positions
		# (matches hm1l.py line 3182: check_exit_conditions right after execute_trade)
		# Without this, positions entered today won't be checked for TP/SL until
		# tomorrow's Phase 1, causing capital and slot differences vs hm1l.py.
		if new_positions:
			earliest_hour = min(
				self._positions[sym].entry_time.hour
				for sym in new_positions
				if sym in self._positions
			)
			for hour in range(earliest_hour + 1, 24):
				check_time = day.replace(
					hour=hour, minute=0, second=0, microsecond=0, tzinfo=timezone.utc
				)
				self._check_positions(check_time)

		# Phase 3: End-of-day equity snapshot
		eod_time = day.replace(hour=23, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
		equity = self._calculate_equity(eod_time)
		self._equity_curve.append((eod_time, equity))

	# ------------------------------------------------------------------
	# Entry Logic (parameterized)
	# ------------------------------------------------------------------

	def _try_entry(self, signal: ScannerSignal, current_time: datetime) -> None:
		symbol = signal.symbol
		
		# 🆕 最后一天不建仓 (只平仓)
		if self._end_date and current_time.date() >= self._end_date.date():
			logger.debug(f"⏭️  跳过建仓: {symbol} (最后一天不建仓)")
			self._update_signal_record(
				symbol, signal.signal_date, "filtered_last_day",
				note="最后一天不建仓"
			)
			return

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

		# Entry gain for logging
		if signal_price > 0:
			entry_gain_pct = float((entry_price - signal_price) / signal_price * 100)
		else:
			entry_gain_pct = 0.0

		# --- Strategy delegation: entry decision ---
		if self.strategy:
			ctx = self._get_engine_context()
			decision = self.strategy.should_enter(
				signal, entry_price, entry_time, signal_price, ctx
			)
			if not decision.accept:
				self._filtered_signals.append({
					"symbol": symbol,
					"time": current_time,
					"reason": decision.reason,
					"metrics": decision.metrics,
				})
				# Update signal record as filtered
				self._update_signal_record(
					symbol, signal.signal_date, f"filtered_{decision.reason}",
					note=decision.reason
				)
				return
		else:
			# Legacy inline logic (backward compat)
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
					# Update signal record as filtered
					self._update_signal_record(
						symbol, signal.signal_date, f"filtered_{result.reason}",
						note=result.reason
					)
					return

		# Position sizing (always engine-side)
		margin = self._capital * self.config.position_size_pct
		max_value = self._capital * Decimal(str(self.config.max_position_value_ratio))
		if margin > max_value:
			margin = max_value
		if margin > self._capital:
			return
		# Capital buffer: hm1l.py reserves 5% buffer
		if margin > self._capital * Decimal("0.95"):
			return

		size = margin * self.config.leverage / entry_price
		self._capital -= margin

		# --- Strategy delegation: position creation ---
		if self.strategy:
			position = self.strategy.create_position(
				signal, entry_price, entry_time, signal_price,
				size, margin, self.config.leverage,
			)
			# Apply engine config for initial TP (strategy may not know config)
			if self.mode == "v2":
				position.tp_pct = self.config.strong_tp_pct
			else:
				position.tp_pct = Decimal(str(self.config.strong_tp_pct / 100))
		else:
			# Legacy inline position creation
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

		# Check consecutive surge (both signal and entry hour >= surge threshold)
		if self.mode == "v2" and hasattr(position, 'is_consecutive_surge'):
			position.is_consecutive_surge = self._check_consecutive_surge_at_entry(
				position.symbol, position.signal_time, position.entry_time
			)

		self._positions[symbol] = position
		self._entries_today += 1

		# Update signal record as entered
		self._update_signal_record(
			symbol, signal.signal_date, "entered",
			entry_time=entry_time.strftime("%Y-%m-%d %H:%M:%S"),
			entry_price=f"{float(entry_price):.6f}"
		)

		if self.verbose:
			self.console.print(
				f"  [green]ENTRY[/green] {symbol} @ {entry_price:.6f} "
				f"at {entry_time.strftime('%H:%M')} "
				f"(surge: {signal.surge_ratio:.1f}x, "
				f"gain: {entry_gain_pct:+.2f}%)"
			)

	def _find_entry_execution(self, symbol: str, start_time: datetime, target_price: Decimal) -> tuple[Optional[datetime], Optional[Decimal]]:
		"""
		Find entry execution in the 5m data of the hour starting at start_time.
		Returns the close price of the first 5m candle (matching hm1l.py behavior).
		"""
		try:
			table = f"K5m{symbol.upper()}"
			start_ts = int(start_time.timestamp() * 1000)
			end_ts = start_ts + 3600 * 1000

			with self._db.conn.cursor() as cur:
				cur.execute(
					f'SELECT open_time, close FROM "{table}" '
					f"WHERE open_time >= %s AND open_time < %s ORDER BY open_time LIMIT 1",
					[start_ts, end_ts],
				)
				row = cur.fetchone()

			if not row:
				return None, None

			ts, close = row
			return from_timestamp_ms(ts), Decimal(str(close))
		except Exception:
			return None, None

	# ------------------------------------------------------------------
	# Position Monitoring & Exit Logic (parameterized)
	# ------------------------------------------------------------------
	def _check_positions(self, current_time: datetime) -> None:
		if not self._positions:
			return

		if self.strategy:
			return self._check_positions_strategy(current_time)

		# Legacy inline logic (backward compat)
		return self._check_positions_legacy(current_time)

	def _check_positions_strategy(self, current_time: datetime) -> None:
		"""Position check delegated to strategy.

		Matches hm1l.py's exit check granularity:
		  - Entry hour: use 5m candles (skip entry candle) for TP/SL
		  - All other hours: use 1h candle high/low for TP/SL
		  - Simultaneous TP+SL on 1h: drill down to 5m to resolve
		"""
		to_close: list[tuple[str, Decimal, datetime, str]] = []
		start_of_hour = current_time - timedelta(hours=1)
		ctx = self._get_engine_context()

		for symbol, pos in list(self._positions.items()):
			hold_hours = (current_time - pos.entry_time).total_seconds() / 3600

			# Skip positions not yet entered at this time
			if hold_hours <= 0:
				continue

			# Update dynamic TP at this hour's timestamp
			if self.strategy:
				self.strategy.update_position(pos, current_time, hold_hours, ctx)

			# Determine if this is the entry hour
			entry_hour_start = pos.entry_time.replace(minute=0, second=0, microsecond=0)
			is_entry_hour = (entry_hour_start == start_of_hour)

			if is_entry_hour:
				# --- Entry hour: use 5m candles (matching hm1l.py lines 3603-3692) ---
				scan_start = pos.entry_time
				scan_end = current_time
				if scan_start >= scan_end:
					continue

				candles = self._get_5m_candles(symbol, scan_start, scan_end)
				exit_found = False

				# Skip the first candle (entry candle itself, matching hm1l.py line 3627)
				candles_after_entry = candles[1:] if len(candles) > 0 else []

				for candle in candles_after_entry:
					ts_ms, c_open, c_high, c_low, c_close = candle
					ts_dt = from_timestamp_ms(ts_ms)
					c_open, c_high, c_low, c_close = [Decimal(str(x)) for x in [c_open, c_high, c_low, c_close]]

					if c_high > pos.max_price:
						pos.max_price = c_high
					if c_low < pos.min_price:
						pos.min_price = c_low

					# Take profit first (price DOWN for SHORT) — matching hm1l.py line 3653
					tp_price = pos.take_profit_price()
					if c_low <= tp_price:
						exec_price = min(tp_price, c_open)
						to_close.append((symbol, exec_price, ts_dt, "take_profit"))
						exit_found = True
						break

					# Then stop loss (price UP for SHORT) — matching hm1l.py line 3681
					sl_price = pos.stop_loss_price(self.config.stop_loss_pct)
					if c_high >= sl_price:
						exec_price = max(sl_price, c_open)
						to_close.append((symbol, exec_price, ts_dt, "stop_loss"))
						exit_found = True
						break

				if exit_found:
					continue

			else:
				# --- Non-entry hour: use 1h candle high/low (matching hm1l.py lines 3818-3893) ---
				hourly_ohlc = self._get_hourly_ohlc(symbol, current_time)
				if hourly_ohlc is not None:
					h_open, h_high, h_low, h_close = hourly_ohlc

					# Update price tracking from 1h candle
					if h_high > pos.max_price:
						pos.max_price = h_high
					if h_low < pos.min_price:
						pos.min_price = h_low

					sl_price = pos.stop_loss_price(self.config.stop_loss_pct)
					tp_price = pos.take_profit_price()

					stop_loss_triggered = h_high >= sl_price
					take_profit_triggered = h_low <= tp_price

					if stop_loss_triggered and take_profit_triggered:
						# Both triggered: drill down to 5m to resolve (hm1l.py lines 3827-3893)
						candles = self._get_5m_candles(symbol, start_of_hour, current_time)
						resolved = False
						for candle in candles:
							ts_ms, c_open, c_high, c_low, c_close = candle
							ts_dt = from_timestamp_ms(ts_ms)
							c_high = Decimal(str(c_high))
							c_low = Decimal(str(c_low))

							# TP first (hm1l.py checks TP before SL in 5m drill-down)
							if c_low <= tp_price:
								to_close.append((symbol, tp_price, current_time, "take_profit"))
								resolved = True
								break
							if c_high >= sl_price:
								to_close.append((symbol, sl_price, current_time, "stop_loss"))
								resolved = True
								break

						if not resolved:
							# Fallback: TP priority (hm1l.py default)
							to_close.append((symbol, tp_price, current_time, "take_profit"))
						continue

					if take_profit_triggered:
						to_close.append((symbol, tp_price, current_time, "take_profit"))
						continue

					if stop_loss_triggered:
						to_close.append((symbol, sl_price, current_time, "stop_loss"))
						continue

			# Hourly checks (max hold, 12h early stop, 24h weak exit, etc.)
			final_price_5m = self._get_price_5m(symbol, current_time)
			final_price_1h = self._get_price(symbol, current_time)
			current_price = final_price_5m or final_price_1h or pos.entry_price

			# Check V2 special states
			if self.mode == "v2" and hasattr(pos, "status") and pos.status in (PositionStatus.OBSERVING, PositionStatus.VIRTUAL_TRACKING):
				# Handle observing: check via 5m candles
				obs_to_close: list[tuple[str, Decimal, str]] = []
				self._handle_observing(pos, current_price, current_time, hold_hours, obs_to_close)
				if obs_to_close:
					sym, pr, re = obs_to_close[0]
					to_close.append((sym, pr, current_time, re))
				continue

			hourly_exit = self.strategy.check_hourly_exit(
				pos, current_price, current_time, hold_hours, ctx
			)
			if hourly_exit:
				if hourly_exit.reason == "_transition_observing":
					if not pos.capital_already_returned:
						self._capital += pos.margin
						pos.capital_already_returned = True
					if self.verbose:
						return_24h = (current_price - pos.entry_price) / pos.entry_price
						self.console.print(
							f"  [yellow]OBSERVE[/yellow] {symbol} "
							f"24h return {float(return_24h)*100:.2f}%"
						)
					continue
				to_close.append((symbol, hourly_exit.price, hourly_exit.time, hourly_exit.reason))
				continue

		# Execute closes
		for symbol, exit_price, exit_time, reason in to_close:
			if symbol in self._positions:
				self._close_position(symbol, exit_price, exit_time, reason)

	def _get_hourly_ohlc(self, symbol: str, dt: datetime) -> Optional[tuple[Decimal, Decimal, Decimal, Decimal]]:
		"""Get 1h candle OHLC for the hour ending at dt."""
		try:
			table = f"K1h{symbol.upper()}"
			hour_start = dt - timedelta(hours=1)
			ts = int(hour_start.timestamp() * 1000)
			with self._db.conn.cursor() as cur:
				cur.execute(
					f'SELECT open, high, low, close FROM "{table}" '
					f"WHERE open_time = %s",
					[ts],
				)
				row = cur.fetchone()
				if row:
					return tuple(Decimal(str(x)) for x in row)
				return None
		except Exception:
			return None

	def _check_positions_legacy(self, current_time: datetime) -> None:
		"""Original inline position check logic (backward compat)."""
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

	def _check_consecutive_surge_at_entry(
		self, symbol: str, signal_time: datetime, entry_time: datetime
	) -> bool:
		"""Check if both signal hour and entry hour had >= threshold × sell volume surge.

		Mirrors hm1l.py _check_consecutive_surge_at_entry:
		  1. Get yesterday's daily sell volume → avg hourly sell volume
		  2. Get signal hour and entry hour sell volumes
		  3. Both must be >= surge_threshold × yesterday avg
		"""
		try:
			threshold = self.config.surge_threshold  # default 10.0

			# Yesterday date
			signal_date = signal_time.replace(hour=0, minute=0, second=0, microsecond=0)
			yesterday = signal_date - timedelta(days=1)
			yesterday_start_ms = int(yesterday.timestamp() * 1000)
			yesterday_end_ms = int(signal_date.timestamp() * 1000)

			with self._db.conn.cursor() as cur:
				# Step 1: yesterday daily sell volume
				daily_table = f"K1d{symbol.upper()}"
				cur.execute(
					f'SELECT volume, active_buy_volume FROM "{daily_table}" '
					f"WHERE open_time >= %s AND open_time < %s",
					[yesterday_start_ms, yesterday_end_ms],
				)
				row = cur.fetchone()
				if not row or not row[0] or not row[1]:
					return False

				yesterday_sell_vol = float(row[0]) - float(row[1])
				avg_hourly_sell = yesterday_sell_vol / 24.0
				if avg_hourly_sell <= 0:
					return False

				# Step 2: signal hour and entry hour sell volumes
				hourly_table = f"K1h{symbol.upper()}"
				signal_hour_ts = int(
					signal_time.replace(minute=0, second=0, microsecond=0).timestamp()
					* 1000
				)
				entry_hour_ts = int(
					entry_time.replace(minute=0, second=0, microsecond=0).timestamp()
					* 1000
				)

				cur.execute(
					f'SELECT open_time, volume, active_buy_volume FROM "{hourly_table}" '
					f"WHERE open_time >= %s AND open_time <= %s ORDER BY open_time",
					[signal_hour_ts, entry_hour_ts],
				)
				hours_data = cur.fetchall()
				if len(hours_data) < 2:
					return False

				# Check last two hours (signal + entry)
				ratios = []
				for _, vol, buy_vol in hours_data:
					if not vol or not buy_vol:
						return False
					sell_vol = float(vol) - float(buy_vol)
					ratios.append(sell_vol / avg_hourly_sell)

				return len(ratios) >= 2 and all(r >= threshold for r in ratios[-2:])
		except Exception:
			return False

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
				strength_2h=getattr(pos, "strength_2h", "strong"),
				strength_12h=getattr(pos, "strength_12h", "strong"),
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

	def generate_report(self, output_dir: Optional[Path] = None, strategy_name: str = "surge_short") -> Path:
		"""Generate detailed CSV report.
		
		Args:
			output_dir: Output directory for the report
			strategy_name: Name of the strategy for the report filename (default: "surge_short")
			
		Returns:
			Path to the generated CSV file
		"""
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
				strength_2h=getattr(t, 'strength_2h', t.coin_strength),
				strength_12h=getattr(t, 'strength_12h', t.coin_strength),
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
		return reporter.generate_full_report(output_dir, strategy_name)

	# ------------------------------------------------------------------
	# Signal Tracking & Logging
	# ------------------------------------------------------------------

	def _setup_logging(self, log_dir: str) -> None:
		"""Set up file logging for backtest execution."""
		import os
		from datetime import datetime, timezone

		os.makedirs(log_dir, exist_ok=True)
		timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
		log_filename = f"hm1l_engine_{timestamp}.log"
		self._log_file_path = os.path.join(log_dir, log_filename)
		
		# 🔧 CRITICAL FIX: Set root logger level to INFO
		# Without this, INFO messages are filtered out before reaching handlers
		root_logger = logging.getLogger()
		root_logger.setLevel(logging.INFO)
		
		# Add file handler to root logger
		file_handler = logging.FileHandler(self._log_file_path, encoding="utf-8")
		file_handler.setLevel(logging.INFO)
		file_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
		root_logger.addHandler(file_handler)
	
		logger.info(f"📝 Log file: {self._log_file_path}")
	
		# 🔧 Force flush to ensure log is written immediately
		file_handler.flush()
		
		# 🔧 Test: Write another message to verify logging works
		logger.info("✅ Logging system initialized successfully")
		file_handler.flush()
		
		print(f"🔍 DEBUG: File handler added, handlers count: {len(root_logger.handlers)}")
		print(f"🔍 DEBUG: Logger level: {root_logger.level}")
		print(f"🔍 DEBUG: File handler level: {file_handler.level}")

	def _record_signal(self, signal: ScannerSignal, confirmation_time: datetime) -> None:
		"""Record a new signal when it's discovered."""
		import uuid
		
		# 🆕 过滤逻辑: 与 hm1l.py 保持一致,确保每个交易对只有一个活跃信号/持仓
		# 1. 检查是否已持仓
		if signal.symbol in self._positions:
			logger.debug(f"⏭️  跳过信号: {signal.symbol} 已持仓")
			return
		
		# 2. 检查是否已有待处理的信号 (status='pending')
		# 注意: 不检查所有历史记录,只检查待处理的信号
		# 这样允许同一交易对在平仓后再次出现新信号
		if any(rec.get("symbol") == signal.symbol and rec.get("status") == "pending" 
		       for rec in self._signal_records):
			logger.debug(f"⏭️  跳过信号: {signal.symbol} 已有待处理信号")
			return

		signal_id = str(uuid.uuid4())[:8]
		earliest_entry_time = confirmation_time  # HM1L enters immediately after confirmation

		self._signal_records.append({
			"signal_id": signal_id,
			"symbol": signal.symbol,
			"signal_date": signal.signal_date.strftime("%Y-%m-%d %H:%M"),
			"signal_time": signal.signal_date.strftime("%Y-%m-%d %H:00:00"),
			"earliest_entry_time": earliest_entry_time.strftime("%Y-%m-%d %H:00:00"),
			"signal_price": float(signal.price),
			"buy_surge_ratio": float(signal.surge_ratio),
			"target_drop_pct": 0.0,  # HM1L doesn't wait for price movement
			"target_price": float(signal.price),
			"status": "pending",
			"entry_time": "",
			"entry_price": "",
			"note": "",
		})

	def _update_signal_record(self, symbol: str, signal_date: datetime, status: str, **kwargs) -> None:
		"""Update signal record status and additional fields."""
		signal_date_str = signal_date.strftime("%Y-%m-%d %H:%M")
		
		# Search from reversed to find the most recent instance
		for rec in reversed(self._signal_records):
			if rec['symbol'] == symbol and rec['signal_date'] == signal_date_str:
				rec['status'] = status
				for key, value in kwargs.items():
					rec[key] = value
				break

	def generate_signal_report(self) -> Optional[str]:
		"""Generate signal feedback CSV report.
		
		Returns:
			Path to generated CSV file, or None if generation failed
		"""
		import os
		import csv
		from datetime import datetime, timezone

		if not self._signal_records:
			logger.info("No signals to report")
			return None

		# Mark remaining pending signals as unfilled
		for rec in self._signal_records:
			if rec.get("status") == "pending":
				rec["status"] = "unfilled"
				if not rec.get("note"):
					rec["note"] = "回测区间内未触发目标价/未成交"

		timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
		os.makedirs("reports", exist_ok=True)
		csv_filename = f"reports/hm1l_signal_{timestamp}.csv"

		try:
			with open(csv_filename, "w", newline="", encoding="utf-8-sig") as csvfile:
				fieldnames = [
					"symbol",
					"buy_surge_ratio",
					"signal_time",
					"signal_date",
					"earliest_entry_time",
					"signal_price",
					"target_drop_pct",
					"target_price",
					"status",
					"entry_time",
					"entry_price",
					"note",
				]
				writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
				writer.writeheader()
				for rec in self._signal_records:
					writer.writerow({k: rec.get(k, "") for k in fieldnames})

			logger.info(f"📄 Signal report generated: {csv_filename}")
			return csv_filename
		except Exception as e:
			logger.error(f"❌ Failed to generate signal report: {e}")
			return None
