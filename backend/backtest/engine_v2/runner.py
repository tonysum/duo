"""Runner — orchestrates the full backtest loop for engine_v2.

Sequence for each trade signal (BTC model):
    1. State machine (Strategy) emits a Signal.
    2. Execution confirms entry via 5m candles.
    3. If entry confirmed → check entry 5m bar for immediate TP/SL.
    4. Scan future 1h candles (with 5m drill-down) for TP/SL.
    5. Account settles PnL.
"""

from __future__ import annotations

import csv
import math
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .strategies import AmplitudeTrade, derive_exit_reason

from .account import Account
from .data_feed import DataFeed
from .execution import Execution


@dataclass
class RunResult:
    """Outcome of a completed backtest run."""
    # ── Core ──────────────────────────────────────────────────────────
    trades: list[AmplitudeTrade]
    initial_capital: float
    final_capital: float
    total_return_pct: float
    win_rate: float
    total_signals: int
    active_trades: int
    winning_trades: int
    losing_trades: int
    cancelled_trades: int
    avg_holding_hours: float
    max_drawdown_pct: float
    execution_time: float

    # ── Risk-Adjusted ─────────────────────────────────────────────────
    profit_factor: float = 0.0        # total_win_amount / total_loss_amount
    expectancy_pct: float = 0.0       # WR*avg_win + (1-WR)*avg_loss (per close)
    avg_win_pct: float = 0.0          # average profit % of winning trades
    avg_loss_pct: float = 0.0         # average loss % (negative) of losing trades
    rr_ratio: float = 0.0             # |avg_win_pct| / |avg_loss_pct|
    sharpe_ratio: float = 0.0         # per-trade mean/std of returns

    # ── Time Efficiency ───────────────────────────────────────────────
    trades_per_month: float = 0.0     # active_trades / backtest months
    avg_win_hold_h: float = 0.0       # avg holding hours for winning trades
    avg_loss_hold_h: float = 0.0      # avg holding hours for losing trades
    capital_utilization_pct: float = 0.0  # sum(hold_hours) / total_hours * 100
    signal_conversion_pct: float = 0.0   # active / total_signals * 100

    # ── Drawdown Quality ──────────────────────────────────────────────
    max_consecutive_losses: int = 0   # worst losing streak (count)
    max_consec_loss_pct: float = 0.0  # cumulative profit_pct during worst streak

    # ── Direction Breakdown ───────────────────────────────────────────
    long_trades: int = 0
    short_trades: int = 0
    long_win_rate: float = 0.0
    short_win_rate: float = 0.0

    # ── Level Breakdown ───────────────────────────────────────────────
    # e.g. {"micro": {"trades":5, "wins":4, "wr":80.0, "avg_ret_pct":42.1}}
    level_stats: dict = field(default_factory=dict)

    # ── Fees ──────────────────────────────────────────────────────────
    total_fees_pct: float = 0.0   # total round-trip fees as % of initial capital

    # ── Equity Curve ──────────────────────────────────────────────────
    equity_curve: list = field(default_factory=list)  # list[(datetime, float)]


class Runner:
    """Orchestrates a complete amplitude backtest run.

    Example (BTC):
        from backend.data.postgres import get_postgres_db
        from backend.strategies.btc_amplitude import BTCAmplitudeStrategy, DEFAULT_AMPLITUDE_LEVELS
        from backend.backtest.engine_v2 import Runner, DataFeed, Execution, Account

        db = get_postgres_db(); db.connect()
        strategy = BTCAmplitudeStrategy()
        feed = DataFeed(db)
        execution = Execution(feed, strategy, "BTCUSDT")
        account = Account(10_000.0, strategy)
        runner = Runner(feed, strategy, execution, account)
        result = runner.run("BTCUSDT", start, end, model="btc")
    """

    def __init__(
        self,
        feed: DataFeed,
        strategy,
        execution: Execution,
        account: Account,
        verbose: bool = True,
        cooling_period_hours: int = 10,
        consolidation_hours: int = 4,
        cycle_days: int = 15,
        consolidation_threshold: float = 1.3,
        weekly_lookback_days: int = 7,
        max_holding_hours: int = 0,
    ) -> None:
        self._feed = feed
        self._strategy = strategy
        self._execution = execution
        self._account = account
        self.verbose = verbose
        self.cooling_period_hours = cooling_period_hours
        self.consolidation_hours = consolidation_hours
        self.cycle_days = cycle_days
        self.consolidation_threshold = consolidation_threshold
        self.weekly_lookback_days = weekly_lookback_days
        self.max_holding_hours = max_holding_hours

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        model: str = "daily",
    ) -> RunResult:
        """Run the full backtest and return a RunResult."""
        t0 = time.perf_counter()
        symbol = symbol.upper()

        if model == "dsx":
            candles_5m = self._feed.load_5m(symbol, start, end)
            if not candles_5m:
                print(f"[Runner] No 5m candle data for {symbol}")
                return self._empty_result(t0)
            if self.verbose:
                print(f"\n=== Engine V2 — {symbol} ({model}) ===")
                print(f"Period : {start.date()} → {end.date()}")
                print(f"Candles: {len(candles_5m)} x 5m loaded")
                print()
            trades = self._run_dsx(symbol, candles_5m)
            duration = time.perf_counter() - t0
            return self._build_result(trades, duration, start, end)

        candles_1h = self._feed.load_1h(symbol, start, end)
        if not candles_1h:
            print(f"[Runner] No 1h candle data for {symbol}")
            return self._empty_result(t0)

        if self.verbose:
            print(f"\n=== Engine V2 — {symbol} ({model}) ===")
            print(f"Period : {start.date()} → {end.date()}")
            print(f"Candles: {len(candles_1h)} x 1h loaded")
            print()

        if model == "daily":
            trades = self._run_btc(symbol, candles_1h)
        elif model == "weekly":
            trades = self._run_weekly(symbol, candles_1h)
        elif model == "hourly":
            trades = self._run_hourly(symbol, candles_1h)
        else:
            raise NotImplementedError(f"model={model!r} not yet supported in engine_v2")

        duration = time.perf_counter() - t0
        return self._build_result(trades, duration, start, end)

    # ------------------------------------------------------------------
    # BTC state machine
    # ------------------------------------------------------------------

    def _run_btc(self, symbol: str, candles_1h) -> list[AmplitudeTrade]:
        """BTC model: searching → cooling → consolidating → monitoring."""
        n = len(candles_1h)
        state = "searching"
        last_swing_level: Optional[str] = None
        cooling_start_idx: Optional[int] = None
        base_price: Optional[float] = None
        base_idx: Optional[int] = None
        trades: list[AmplitudeTrade] = []

        for idx in range(n):
            c = candles_1h[idx]
            current_price = c.close

            # ── searching ─────────────────────────────────────────────
            if state == "searching":
                if idx < 24:
                    continue
                window = candles_1h[idx - 24: idx + 1]
                daily_amp = self._feed.load_daily_amp(symbol, c.open_time)
                result = self._strategy.detect_swing_completion(window, daily_amp)
                if result:
                    level_key, direction, swing_pct = result
                    if self.verbose:
                        lv = self._strategy.level_map[level_key]
                        print(
                            f"  🔔 {lv.name}波动 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"振幅:{swing_pct:.1f}% 方向:{direction}"
                        )
                    last_swing_level = level_key
                    cooling_start_idx = idx
                    state = "cooling"

            # ── cooling ───────────────────────────────────────────────
            elif state == "cooling":
                if idx - cooling_start_idx >= self.cooling_period_hours:
                    state = "consolidating"

            # ── consolidating ─────────────────────────────────────────
            elif state == "consolidating":
                recent = candles_1h[max(0, idx - self.consolidation_hours + 1): idx + 1]
                if self._strategy.check_consolidation(recent):
                    base_price = current_price
                    base_idx = idx
                    if self.verbose:
                        lv = self._strategy.level_map[last_swing_level]
                        print(
                            f"  📍 基准价 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${base_price:,.2f} 级别:{lv.name}"
                        )
                    state = "monitoring"

            # ── monitoring ────────────────────────────────────────────
            elif state == "monitoring":
                hours_since_base = idx - base_idx
                change_pct = self._strategy.breakout_pct(current_price, base_price)
                lv = self._strategy.level_map[last_swing_level]

                has_open = any(
                    t.status == "filled" and t.result == "pending"
                    for t in trades
                )

                if not has_open and self._strategy.should_enter_long(change_pct, last_swing_level):
                    tp, sl = self._strategy.calculate_tp_sl(current_price, "long", last_swing_level)
                    trades.append(AmplitudeTrade(
                        entry_time=c.open_time,
                        entry_price=current_price,
                        base_price=base_price,
                        direction="long",
                        level=last_swing_level,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    ))
                    if self.verbose:
                        print(
                            f"  🚀 向上突破 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${current_price:,.0f} +{change_pct:.2f}%"
                        )
                    state = "searching"
                    base_price = None

                elif not has_open and self._strategy.should_enter_short(change_pct, last_swing_level):
                    tp, sl = self._strategy.calculate_tp_sl(current_price, "short", last_swing_level)
                    trades.append(AmplitudeTrade(
                        entry_time=c.open_time,
                        entry_price=current_price,
                        base_price=base_price,
                        direction="short",
                        level=last_swing_level,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    ))
                    if self.verbose:
                        print(
                            f"  🔻 向下突破 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${current_price:,.0f} {change_pct:.2f}%"
                        )
                    state = "searching"
                    base_price = None

                elif hours_since_base > self.cycle_days * 24:
                    state = "searching"
                    base_price = None

        if self.verbose:
            print(f"\n  State machine done. {len(trades)} signals generated.\n")

        # Resolve all trades (entry confirmation + TP/SL)
        self._resolve_trades(symbol, candles_1h, trades, model="daily")
        return trades

    # ------------------------------------------------------------------
    # Hourly state machine — solr1 replication (72h rolling window)
    # ------------------------------------------------------------------

    def _run_hourly(self, symbol: str, candles_1h) -> list[AmplitudeTrade]:
        """Hourly model — self-contained state machine replicating solr1 EXACTLY.

        solr1 state machine (lines 842-1230):
          searching  → detect swing → cooling
          cooling    → timer expires → consolidating
          consolidating → check_consolidation → monitoring (create pending orders)
          monitoring → breakout confirmed → fill trade → **back to searching**
          searching  → pending_cooling=True → cooling (from trade exit time)

        Key differences from previous V2 version:
          1. Breakout → searching (NOT cooling). Cooling only starts when a
             filled trade actually exits (via pending_cooling flag).
          2. Every tick: pre-check all filled trades for exit conditions.
          3. Trade level at consolidation: current_market_level, promoted to
             last_swing_level if it's a higher amplitude tier (solr1 line 1020).
          4. current_market_level recomputed every tick from 72h window amplitude
             using condition-1 only (no hourly_amp_threshold).
        """
        n = len(candles_1h)
        trades: list[AmplitudeTrade] = []
        lo = self._strategy.hourly_lookback

        if n < lo:
            return trades

        # Pre-build candle index for O(log n) lookups
        candle_idx_cache = self._build_candle_index(candles_1h)

        state              = "searching"
        base_price: Optional[float] = None
        base_idx:   Optional[int]   = None
        last_swing_level: Optional[str]    = None
        current_market_level: Optional[str] = self._strategy.levels[-1].key
        trade_level: Optional[str]         = None
        cooling_start_time: Optional[datetime] = None  # solr1: time-based cooling
        pending_cooling = False         # solr1 line 850
        pending_cooling_time: Optional[datetime] = None  # exit time for post-trade cooling
        post_trade_cooling = False      # True = cooling from trade exit, end → searching

        # Track in-flight trades for real-time exit detection
        open_trades: list[tuple[AmplitudeTrade, int, float, float]] = []
        # Each entry: (trade, entry_candle_idx, tp_price, sl_price)

        for idx in range(lo, n):
            c      = candles_1h[idx]
            window = candles_1h[idx - lo: idx + 1]

            # ── Update current_market_level every tick (solr1 lines 867-876) ──
            w_high = max(cc.high for cc in window)
            w_low  = min(cc.low  for cc in window)
            w_amp  = (w_high - w_low) / w_low * 100 if w_low > 0 else 0.0
            current_market_level = self._strategy.levels[-1].key
            for lv_tick in self._strategy.levels:
                if w_amp >= lv_tick.amplitude:
                    current_market_level = lv_tick.key
                    break

            # ── Real-time exit detection for filled trades (solr1 lines 882-928) ──
            still_open = []
            for ot_trade, ot_entry_idx, ot_tp, ot_sl in open_trades:
                # Check if current candle triggers TP/SL
                hit_tp = hit_sl = False
                if ot_trade.direction == "long":
                    hit_tp = c.high >= ot_tp
                    hit_sl = c.low  <= ot_sl
                else:
                    hit_tp = c.low  <= ot_tp
                    hit_sl = c.high >= ot_sl

                if hit_tp or hit_sl:
                    # Resolve via execution for precise 5m drill-down
                    res, etime, hold, to_price = self._execution.resolve_exit(
                        candles_1h, ot_entry_idx, ot_tp, ot_sl, ot_trade.direction,
                        max_holding_hours=self.max_holding_hours,
                        filled_time=ot_trade.filled_time,
                    )
                    if res in ("target", "stop_loss", "timeout"):
                        self._account.close_position(ot_trade, res, etime, hold,
                                                     timeout_exit_price=to_price)
                        if self.verbose:
                            icon = "✅" if res == "target" else ("⏰" if res == "timeout" else "❌")
                            print(f"  {icon} {ot_trade.direction:5} [{ot_trade.level}] "
                                  f"{ot_trade.entry_time.strftime('%m-%d %H:%M')} → "
                                  f"{etime.strftime('%m-%d %H:%M') if etime else '?'}  "
                                  f"{ot_trade.result}")
                        # Mark pending_cooling (solr1 line 922)
                        pending_cooling = True
                        pending_cooling_time = etime or c.open_time
                        continue  # removed from open_trades
                # Still alive
                still_open.append((ot_trade, ot_entry_idx, ot_tp, ot_sl))
            open_trades = still_open

            # ── searching (solr1 lines 934-960) ──────────────────────────
            # NOTE: solr1 uses a strict if/elif chain for all states.
            # When a state transitions (e.g. cooling → consolidating),
            # the target state's block does NOT run on the same tick.
            if state == "searching":
                # Check pending_cooling first (solr1 line 951-957)
                # In solr1, a filled trade stays "active" until current_time
                # >= exit_time (position counting at line 938-942). So
                # pending_cooling is only processed on the FIRST tick after
                # exit. We replicate this by delaying until c.open_time
                # >= pending_cooling_time (the 5m exit time).
                if pending_cooling:
                    if (pending_cooling_time is not None
                            and c.open_time < pending_cooling_time):
                        # Trade still active — solr1 skips entire tick (line 948)
                        continue
                    cooling_start_time = c.open_time
                    state = "cooling"
                    pending_cooling = False
                    if self.verbose:
                        print(f"  🕒 Post-trade cooling at "
                              f"{c.open_time.strftime('%m-%d %H:%M')}")
                    continue

                # Active position check (solr1 line 947)
                if open_trades:
                    continue   # skip new signal search while holding

                result = self._strategy.detect_swing_hourly(window)
                if result:
                    level_key, direction, swing_pct = result
                    last_swing_level = level_key
                    cooling_start_time = c.open_time  # solr1: use actual time
                    state = "cooling"
                    if self.verbose:
                        print(f"  📈 Swing {direction} [{level_key}] "
                              f"{c.open_time.strftime('%m-%d %H:%M')} "
                              f"amp={swing_pct:.1f}%")

            # ── cooling (solr1 lines 980-989) ────────────────────────────
            # cooling ALWAYS transitions to consolidating (line 989).
            elif state == "cooling":
                hours_since_cooling = (
                    (c.open_time - cooling_start_time).total_seconds() / 3600
                )
                if hours_since_cooling >= self._strategy.cooling_period_hours:
                    state = "consolidating"

            # ── consolidating ─────────────────────────────────────────────
            elif state == "consolidating":
                result = self._strategy.detect_swing_hourly(window)
                if result:
                    level_key, _, _ = result
                    # solr1 line 1002-1003: unconditionally update last_swing_level
                    last_swing_level = level_key

                recent = candles_1h[max(0, idx - self._strategy.consolidation_hours + 1): idx + 1]
                if self._strategy.check_consolidation(recent):
                    base_price = c.close
                    base_idx   = idx

                    # solr1 line 1014-1023: start with current_market_level,
                    # promote to last_swing_level if it has higher amplitude
                    trade_level = current_market_level
                    if (last_swing_level and
                        self._strategy.level_map[last_swing_level].amplitude >
                        self._strategy.level_map[trade_level].amplitude):
                        trade_level = last_swing_level

                    state = "monitoring"
                    if self.verbose:
                        print(f"  🟡 Consolidation {c.open_time.strftime('%m-%d %H:%M')} "
                              f"base=${base_price:,.2f}  "
                              f"mkt={current_market_level}  swing={last_swing_level}  "
                              f"trade={trade_level}")

            # ── monitoring (solr1 lines 1089-1230) ────────────────────────
            elif state == "monitoring":
                lv            = self._strategy.level_map[trade_level]
                current_price = c.close
                change_pct    = self._strategy.breakout_pct(current_price, base_price)
                hours_since_base = idx - base_idx

                # solr1 line 1093: breakout confirmation uses
                # last_swing_level, NOT trade_level (current_level).
                # This is an inconsistency in solr1 but we must replicate it.
                breakout_level = last_swing_level or trade_level
                direction: Optional[str] = None
                if self._strategy.should_enter_long(change_pct, breakout_level):
                    direction = "long"
                elif self._strategy.should_enter_short(change_pct, breakout_level):
                    direction = "short"

                if direction is not None:
                    # solr1 pre-calculates entry price: base_price * (1 ± confirm%)
                    confirm_pct = lv.confirm
                    if direction == "long":
                        entry_price = base_price * (1 + confirm_pct / 100)
                    else:
                        entry_price = base_price * (1 - confirm_pct / 100)

                    tp, sl = self._strategy.calculate_tp_sl(
                        entry_price, direction, trade_level
                    )
                    trade = AmplitudeTrade(
                        entry_time=c.open_time,
                        entry_price=entry_price,
                        base_price=base_price,
                        direction=direction,
                        level=trade_level,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    )
                    trade.stop_loss_price = sl
                    trade.stop_loss_pct   = lv.stop_loss_pct

                    # ── Limit order fill: search from signal_time ──
                    # In reality, a limit order at entry_price would be filled
                    # as soon as the market touches it, starting from signal_time
                    # (consolidation), not from the monitoring confirmation hour.
                    signal_time = candles_1h[base_idx].open_time
                    trade.entry_time = signal_time  # CSV: 信号时间 = consolidation time

                    # Search 5m candles from signal_time to end of current hour
                    search_end = c.open_time + timedelta(hours=1)
                    all_5m = self._execution._feed.load_5m(
                        self._execution._symbol, signal_time, search_end
                    )
                    found_fill = False
                    for c5 in all_5m:
                        touched = (
                            (direction == "long"  and c5.high >= entry_price)
                            or (direction == "short" and c5.low  <= entry_price)
                        )
                        if touched:
                            # Round to 1h boundary for state machine consistency
                            fill_1h = c5.open_time.replace(minute=0, second=0, microsecond=0)
                            trade.filled_time = fill_1h
                            trade.status = "filled"
                            found_fill = True
                            break

                    if not found_fill:
                        # Fallback: 1h candle check (shouldn't happen if monitoring confirmed)
                        trade.filled_time = c.open_time
                        trade.status = "filled"

                    # Single-position enforcement
                    if open_trades:
                        self._account.cancel_position(trade, "已有持仓")
                        continue

                    # Open position + track for real-time exit
                    self._account.open_position(trade)
                    trades.append(trade)
                    # Use actual fill candle index (not monitoring confirmation index)
                    fill_idx = idx  # fallback
                    if trade.filled_time:
                        for fi in range(idx, -1, -1):
                            if candles_1h[fi].open_time == trade.filled_time:
                                fill_idx = fi
                                break
                    open_trades.append((trade, fill_idx, tp, sl))

                    if self.verbose:
                        print(f"  📗 {'Long' if direction == 'long' else 'Short'} "
                              f"entry [{trade_level}] "
                              f"{c.open_time.strftime('%m-%d %H:%M')} "
                              f"${entry_price:,.2f} ({change_pct:+.2f}%)")

                    # ── Immediate exit resolution ──
                    # Since the fill may have occurred hours/days before the
                    # monitoring confirmation (limit order model), check if
                    # TP/SL was already hit between fill_time and now.
                    # Start from fill_idx (not +1) — execution.py filters
                    # entry-bar 5m candles via filled_time to avoid bias.
                    res, etime, hold, to_price = self._execution.resolve_exit(
                        candles_1h, fill_idx, tp, sl, direction,
                        max_holding_hours=self.max_holding_hours,
                        filled_time=trade.filled_time,
                    )
                    if res in ("target", "stop_loss", "timeout"):
                        self._account.close_position(trade, res, etime, hold,
                                                     timeout_exit_price=to_price)
                        if self.verbose:
                            icon = "✅" if res == "target" else ("⏰" if res == "timeout" else "❌")
                            print(f"  {icon} {direction:5} [{trade_level}] "
                                  f"{trade.entry_time.strftime('%m-%d %H:%M')} → "
                                  f"{etime.strftime('%m-%d %H:%M') if etime else '?'}  "
                                  f"{trade.result}")
                        pending_cooling = True
                        pending_cooling_time = etime or c.open_time
                        open_trades = [ot for ot in open_trades if ot[0] is not trade]

                    # ── Breakout → back to searching (solr1 line 1221) ──
                    state = "searching"
                    base_price = None
                    base_idx   = None

                elif hours_since_base > self._strategy.cycle_days * 24:
                    state = "searching"
                    base_price = None

        # Close any remaining open trades at end of data
        for ot_trade, ot_entry_idx, ot_tp, ot_sl in open_trades:
            res, etime, hold, to_price = self._execution.resolve_exit(
                candles_1h, ot_entry_idx, ot_tp, ot_sl, ot_trade.direction,
                max_holding_hours=self.max_holding_hours,
                filled_time=ot_trade.filled_time,
            )
            if res in ("target", "stop_loss", "timeout"):
                self._account.close_position(ot_trade, res, etime, hold,
                                             timeout_exit_price=to_price)
            else:
                self._account.mark_pending(ot_trade)

        if self.verbose:
            print(f"\n  Hourly state machine done. {len(trades)} signals.\n")

        return trades

    # ------------------------------------------------------------------
    # DSX state machine — 5m resolution (三币同仓)
    # ------------------------------------------------------------------

    def _run_dsx(self, symbol: str, candles_5m) -> list[AmplitudeTrade]:
        """DSX model — 5m resolution state machine.

        Same logic as _run_hourly but operating on 5m candles:
          - lookback window = hourly_lookback * 12 bars (72h = 864 bars)
          - consolidation   = consolidation_hours * 12 bars (4h = 48 bars)
          - cooling period   = time-based (already was)
          - cycle timeout    = time-based (converted from bar-count)
          - entry/exit at exact 5m bar — no drill-down needed
        """
        BARS_PER_HOUR = 12
        n = len(candles_5m)
        trades: list[AmplitudeTrade] = []
        lo = self._strategy.hourly_lookback * BARS_PER_HOUR
        consol_bars = self._strategy.consolidation_hours * BARS_PER_HOUR

        if n < lo:
            return trades

        state              = "searching"
        base_price: Optional[float] = None
        base_time:  Optional[datetime] = None
        base_idx:   Optional[int]   = None
        last_swing_level: Optional[str]    = None
        current_market_level: Optional[str] = self._strategy.levels[-1].key
        trade_level: Optional[str]         = None
        cooling_start_time: Optional[datetime] = None
        pending_cooling = False
        pending_cooling_time: Optional[datetime] = None
        post_trade_cooling = False

        # Track in-flight trades for real-time exit detection
        open_trades: list[tuple[AmplitudeTrade, float, float]] = []
        # Each entry: (trade, tp_price, sl_price)

        for idx in range(lo, n):
            c      = candles_5m[idx]
            window = candles_5m[idx - lo: idx + 1]

            # ── Update current_market_level every tick ──
            w_high = max(cc.high for cc in window)
            w_low  = min(cc.low  for cc in window)
            w_amp  = (w_high - w_low) / w_low * 100 if w_low > 0 else 0.0
            current_market_level = self._strategy.levels[-1].key
            for lv_tick in self._strategy.levels:
                if w_amp >= lv_tick.amplitude:
                    current_market_level = lv_tick.key
                    break

            # ── Real-time exit detection for filled trades ──
            still_open = []
            for ot_trade, ot_tp, ot_sl in open_trades:
                hit_tp = hit_sl = False
                if ot_trade.direction == "long":
                    hit_tp = c.high >= ot_tp
                    hit_sl = c.low  <= ot_sl
                else:
                    hit_tp = c.low  <= ot_tp
                    hit_sl = c.high >= ot_sl

                # Timeout check
                hit_timeout = False
                if self.max_holding_hours > 0 and ot_trade.filled_time:
                    hold_hours = (c.open_time - ot_trade.filled_time).total_seconds() / 3600
                    if hold_hours >= self.max_holding_hours:
                        hit_timeout = True

                if hit_tp or hit_sl or hit_timeout:
                    if hit_tp:
                        result_str = "target"
                        exit_price = ot_tp
                    elif hit_sl:
                        result_str = "stop_loss"
                        exit_price = ot_sl
                    else:
                        result_str = "timeout"
                        exit_price = c.close

                    # TP/SL priority when both hit on same bar
                    if hit_tp and hit_sl and not hit_timeout:
                        result_str, exit_price = self._resolve_5m_priority(
                            c, ot_tp, ot_sl, ot_trade.direction
                        )

                    exit_time = c.open_time
                    hold_h = (
                        (exit_time - ot_trade.filled_time).total_seconds() / 3600
                        if ot_trade.filled_time else 0.0
                    )
                    self._account.close_position(
                        ot_trade, result_str, exit_time, hold_h,
                        timeout_exit_price=exit_price if result_str == "timeout" else None,
                    )
                    if self.verbose:
                        icon = "✅" if result_str == "target" else (
                            "⏰" if result_str == "timeout" else "❌"
                        )
                        print(
                            f"  {icon} {ot_trade.direction:5} [{ot_trade.level}] "
                            f"{ot_trade.entry_time.strftime('%m-%d %H:%M')} → "
                            f"{exit_time.strftime('%m-%d %H:%M')}  "
                            f"{ot_trade.result}"
                        )
                    pending_cooling = True
                    pending_cooling_time = exit_time
                    continue  # removed from open_trades

                still_open.append((ot_trade, ot_tp, ot_sl))
            open_trades = still_open

            # ── searching ──
            if state == "searching":
                if pending_cooling:
                    if (pending_cooling_time is not None
                            and c.open_time < pending_cooling_time):
                        continue
                    cooling_start_time = c.open_time
                    state = "cooling"
                    pending_cooling = False
                    if self.verbose:
                        print(f"  🕒 Post-trade cooling at "
                              f"{c.open_time.strftime('%m-%d %H:%M')}")
                    continue

                if open_trades:
                    continue

                result = self._strategy.detect_swing_hourly(window)
                if result:
                    level_key, direction, swing_pct = result
                    last_swing_level = level_key
                    cooling_start_time = c.open_time
                    state = "cooling"
                    if self.verbose:
                        print(f"  📈 Swing {direction} [{level_key}] "
                              f"{c.open_time.strftime('%m-%d %H:%M')} "
                              f"amp={swing_pct:.1f}%")

            # ── cooling (time-based) ──
            elif state == "cooling":
                hours_since_cooling = (
                    (c.open_time - cooling_start_time).total_seconds() / 3600
                )
                if hours_since_cooling >= self._strategy.cooling_period_hours:
                    state = "consolidating"

            # ── consolidating ──
            elif state == "consolidating":
                result = self._strategy.detect_swing_hourly(window)
                if result:
                    level_key, _, _ = result
                    last_swing_level = level_key

                # DSX: window_data = df.iloc[idx-48:idx+1] → 49 items
                recent = candles_5m[max(0, idx - consol_bars): idx + 1]
                # Inline consolidation check (can't use strategy.check_consolidation
                # because it truncates to consolidation_hours bars, not consol_bars)
                if len(recent) >= consol_bars:
                    r_high = max(rc.high for rc in recent)
                    r_low  = min(rc.low  for rc in recent)
                    r_amp  = (r_high - r_low) / r_low * 100 if r_low > 0 else 999.0
                    is_consolidated = r_amp < self._strategy.consolidation_threshold
                else:
                    is_consolidated = False
                if is_consolidated:
                    base_price = c.close
                    base_time  = c.open_time
                    base_idx   = idx

                    trade_level = current_market_level
                    if (last_swing_level and
                        self._strategy.level_map[last_swing_level].amplitude >
                        self._strategy.level_map[trade_level].amplitude):
                        trade_level = last_swing_level

                    state = "monitoring"
                    if self.verbose:
                        print(f"  🟡 Consolidation {c.open_time.strftime('%m-%d %H:%M')} "
                              f"base=${base_price:,.2f}  "
                              f"mkt={current_market_level}  swing={last_swing_level}  "
                              f"trade={trade_level}")

            # ── monitoring ──
            elif state == "monitoring":
                lv            = self._strategy.level_map[trade_level]
                current_price = c.close
                change_pct    = self._strategy.breakout_pct(current_price, base_price)

                # Cycle timeout — time-based
                hours_since_base = (
                    (c.open_time - base_time).total_seconds() / 3600
                    if base_time else 0
                )

                breakout_level = last_swing_level or trade_level
                direction: Optional[str] = None
                if self._strategy.should_enter_long(change_pct, breakout_level):
                    direction = "long"
                elif self._strategy.should_enter_short(change_pct, breakout_level):
                    direction = "short"

                if direction is not None:
                    # DSX logic: signal_price = limit order price, entry_price = actual fill
                    confirm_pct = lv.confirm
                    if direction == "long":
                        signal_price = base_price * (1 + confirm_pct / 100)
                    else:
                        signal_price = base_price * (1 - confirm_pct / 100)

                    # DSX: entry_price = current_price (market price at breakout)
                    entry_price = c.close

                    # TP and SL both from entry_price (actual fill)
                    if direction == "long":
                        tp = entry_price * (1 + lv.take_profit_pct / 100)
                        sl = entry_price * (1 - lv.stop_loss_pct / 100)
                    else:
                        tp = entry_price * (1 - lv.take_profit_pct / 100)
                        sl = entry_price * (1 + lv.stop_loss_pct / 100)

                    trade = AmplitudeTrade(
                        entry_time=base_time,   # signal_time = consolidation time
                        entry_price=entry_price,
                        base_price=base_price,
                        direction=direction,
                        level=trade_level,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    )
                    trade.stop_loss_price = sl
                    trade.stop_loss_pct   = lv.stop_loss_pct

                    # Fill at current 5m bar (at exact 5m resolution)
                    trade.filled_time = c.open_time
                    trade.status = "filled"

                    # Single-position enforcement
                    if open_trades:
                        self._account.cancel_position(trade, "已有持仓")
                        state = "searching"
                        base_price = None
                        base_time  = None
                        continue

                    # Open position + track
                    self._account.open_position(trade)
                    trades.append(trade)
                    open_trades.append((trade, tp, sl))

                    if self.verbose:
                        print(
                            f"  📗 {'Long' if direction == 'long' else 'Short'} "
                            f"entry [{trade_level}] "
                            f"{c.open_time.strftime('%m-%d %H:%M')} "
                            f"${entry_price:,.2f} ({change_pct:+.2f}%)"
                        )

                    # DSX: check TP/SL on fill bar itself
                    hit_tp_fill = hit_sl_fill = False
                    if direction == "long":
                        hit_tp_fill = c.high >= tp
                        hit_sl_fill = c.low  <= sl
                    else:
                        hit_tp_fill = c.low  <= tp
                        hit_sl_fill = c.high >= sl

                    if hit_tp_fill or hit_sl_fill:
                        if hit_tp_fill and hit_sl_fill:
                            fill_result, fill_exit_price = self._resolve_5m_priority(
                                c, tp, sl, direction
                            )
                        elif hit_tp_fill:
                            fill_result, fill_exit_price = "target", tp
                        else:
                            fill_result, fill_exit_price = "stop_loss", sl

                        self._account.close_position(
                            trade, fill_result, c.open_time, 0.0,
                        )
                        # Remove from open_trades
                        open_trades = [(ot, otp, osl) for ot, otp, osl in open_trades if ot is not trade]
                        pending_cooling = True
                        pending_cooling_time = c.open_time
                        if self.verbose:
                            icon = "✅" if fill_result == "target" else "❌"
                            print(
                                f"  {icon} {direction:5} [{trade_level}] "
                                f"fill-bar exit → {fill_result}"
                            )

                    state = "searching"
                    base_price = None
                    base_time  = None

                elif hours_since_base > self._strategy.cycle_days * 24:
                    state = "searching"
                    base_price = None
                    base_time  = None

        # Close remaining open trades at end of data
        for ot_trade, ot_tp, ot_sl in open_trades:
            self._account.mark_pending(ot_trade)

        if self.verbose:
            print(f"\n  DSX state machine done. {len(trades)} signals.\n")

        return trades

    @staticmethod
    def _resolve_5m_priority(
        c, tp_price: float, sl_price: float, direction: str
    ) -> tuple[str, float]:
        """Resolve TP/SL priority on a single 5m bar using OHLC order."""
        if direction == "long":
            # Long: SL hit when low <= sl, TP hit when high >= tp
            # If open <= sl, SL happened first
            if c.open <= sl_price:
                return "stop_loss", sl_price
            # If open >= tp, TP happened first
            if c.open >= tp_price:
                return "target", tp_price
            # Both hit: assume SL first if low appears before high
            # Heuristic: if close < open (bearish bar), SL more likely first
            if c.close < c.open:
                return "stop_loss", sl_price
            return "target", tp_price
        else:
            # Short: SL hit when high >= sl, TP hit when low <= tp
            if c.open >= sl_price:
                return "stop_loss", sl_price
            if c.open <= tp_price:
                return "target", tp_price
            if c.close > c.open:
                return "stop_loss", sl_price
            return "target", tp_price


    def _run_weekly(self, symbol: str, candles_1h) -> list[AmplitudeTrade]:
        """Weekly model: ready → consolidating → monitoring → cooling → ready.

        Level is determined by the previous 7-day high/low amplitude.
        Mirrors _run_weekly_state_machine in amplitude_engine.py exactly.
        """
        n = len(candles_1h)
        trades: list[AmplitudeTrade] = []

        if not candles_1h:
            return trades

        # Determine initial level from the first candle's date
        initial_level = self._get_weekly_level(symbol, candles_1h[0].open_time)
        if self.verbose:
            lv0 = self._strategy.level_map[initial_level]
            print(f"  📅 初始级别: {lv0.name}")

        state = "ready"
        current_level_key: str = initial_level
        cooling_start_idx: Optional[int] = None
        base_price: Optional[float] = None
        base_idx: Optional[int] = None

        for idx in range(n):
            c = candles_1h[idx]
            current_price = c.close

            # ── ready ─────────────────────────────────────────────────
            # Print level info and immediately transition to consolidating
            # (state not checked for consolidation on same candle as ready)
            if state == "ready":
                if self.verbose:
                    lv = self._strategy.level_map[current_level_key]
                    print(
                        f"  📅 新交易周期 {c.open_time.strftime('%m-%d %H:%M')} "
                        f"级别:{lv.name} 确认:{lv.confirm}% "
                        f"止盈:{lv.take_profit_pct}% 杠杆:{lv.leverage}x"
                    )
                state = "consolidating"

            # ── consolidating ─────────────────────────────────────────
            elif state == "consolidating":
                recent = candles_1h[max(0, idx - self.consolidation_hours + 1): idx + 1]
                if self._strategy.check_consolidation(recent):
                    base_price = current_price
                    base_idx = idx
                    if self.verbose:
                        lv = self._strategy.level_map[current_level_key]
                        print(
                            f"  📍 基准价 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${base_price:,.2f} 级别:{lv.name}"
                        )
                    state = "monitoring"

            # ── monitoring ────────────────────────────────────────────
            elif state == "monitoring":
                hours_since_base = idx - base_idx
                change_pct = self._strategy.breakout_pct(current_price, base_price)
                lv = self._strategy.level_map[current_level_key]

                has_open = any(
                    t.status == "filled" and t.result == "pending"
                    for t in trades
                )

                if not has_open and self._strategy.should_enter_long(change_pct, current_level_key):
                    tp, sl = self._strategy.calculate_tp_sl(current_price, "long", current_level_key)
                    trades.append(AmplitudeTrade(
                        entry_time=c.open_time,
                        entry_price=current_price,
                        base_price=base_price,
                        direction="long",
                        level=current_level_key,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    ))
                    if self.verbose:
                        print(
                            f"  🚀 向上突破 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${current_price:,.0f} +{change_pct:.2f}%"
                        )
                    cooling_start_idx = idx
                    state = "cooling"
                    base_price = None

                elif not has_open and self._strategy.should_enter_short(change_pct, current_level_key):
                    tp, sl = self._strategy.calculate_tp_sl(current_price, "short", current_level_key)
                    trades.append(AmplitudeTrade(
                        entry_time=c.open_time,
                        entry_price=current_price,
                        base_price=base_price,
                        direction="short",
                        level=current_level_key,
                        target_pct=lv.take_profit_pct,
                        target_price=tp,
                        leverage=lv.leverage,
                    ))
                    if self.verbose:
                        print(
                            f"  🔻 向下突破 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"${current_price:,.0f} {change_pct:.2f}%"
                        )
                    cooling_start_idx = idx
                    state = "cooling"
                    base_price = None

                elif hours_since_base > self.cycle_days * 24:
                    # Timeout — enter cooling, recalculate level after cooldown
                    if self.verbose:
                        print(
                            f"  ⏰ 监控超时 {c.open_time.strftime('%m-%d %H:%M')} 进入冷却"
                        )
                    cooling_start_idx = idx
                    state = "cooling"
                    base_price = None

            # ── cooling ───────────────────────────────────────────────
            elif state == "cooling":
                if idx - cooling_start_idx >= self.cooling_period_hours:
                    # Recalculate weekly level
                    current_level_key = self._get_weekly_level(symbol, c.open_time)
                    if self.verbose:
                        lv = self._strategy.level_map[current_level_key]
                        print(
                            f"  🔄 冷却结束 {c.open_time.strftime('%m-%d %H:%M')} "
                            f"新级别:{lv.name}"
                        )
                    state = "ready"

        if self.verbose:
            print(f"\n  State machine done. {len(trades)} signals generated.\n")

        self._resolve_trades(symbol, candles_1h, trades, model="weekly")
        return trades

    def _get_weekly_level(self, symbol: str, dt) -> str:
        """Query previous 7-day high/low and map to level key."""
        result = self._feed.load_weekly_high_low(
            symbol, dt, lookback_days=self.weekly_lookback_days
        )
        if result:
            weekly_high, weekly_low = result
            return self._strategy.determine_weekly_level(weekly_high, weekly_low)
        return "micro"



    def _resolve_trades(
        self,
        symbol: str,
        candles_1h,
        trades: list[AmplitudeTrade],
        model: str = "btc",
    ) -> None:
        """Two-pass resolution: Pass 1 = entry/exit times; Pass 2 = capital.

        For the weekly model, falls back to 1h candle check when 5m data is absent,
        mirroring _analyse_trades in amplitude_engine.py exactly.
        """

        # ── Build candle index once for O(log n) lookups ─────────────
        candle_idx_cache = self._build_candle_index(candles_1h)

        # ── Pass 1: resolve entry / exit for each trade ─────────────
        resolved = []  # (trade, filled_time, exit_time, result_str)

        for trade in trades:
            if trade.result == "cancelled":
                resolved.append((trade, None, None, "cancelled"))
                continue

            lv = self._strategy.level_map[trade.level]

            # Step 1: Entry confirmation via 5m
            entry_5m = self._execution.find_entry(
                trade.entry_time, trade.entry_price, trade.direction
            )

            filled_time: Optional[datetime] = None
            if entry_5m is not None:
                filled_time = entry_5m.open_time
            elif model == "weekly":
                # Step 2: 1h candle fallback (weekly model only)
                entry_idx_1h = self._find_candle_idx(
                    candles_1h, trade.entry_time, index=candle_idx_cache
                )
                if entry_idx_1h is not None:
                    c1h = candles_1h[entry_idx_1h]
                    touched = (
                        (trade.direction == "long" and c1h.low <= trade.entry_price) or
                        (trade.direction == "short" and c1h.high >= trade.entry_price)
                    )
                    if touched:
                        filled_time = trade.entry_time

            if filled_time is None:
                self._account.cancel_position(trade, "5m/1h未触及入场价")
                resolved.append((trade, None, None, "cancelled"))
                continue

            trade.status = "filled"
            trade.filled_time = filled_time

            # TP / SL prices
            tp_price, sl_price = self._strategy.calculate_tp_sl(
                trade.entry_price, trade.direction, trade.level
            )
            trade.stop_loss_price = sl_price
            trade.stop_loss_pct = lv.stop_loss_pct

            # O(log n) lookup via pre-built index
            # NOTE: entry_5m bar is skipped inside execution.py via filled_time
            # filter, so we pass entry_idx directly (not +1). This ensures
            # TP/SL hits within the entry hour (after the fill bar) are caught.
            entry_idx = self._find_candle_idx(
                candles_1h, trade.entry_time, index=candle_idx_cache
            )
            if entry_idx is None:
                resolved.append((trade, filled_time, None, "pending"))
                continue

            result, exit_time, holding, to_price = self._execution.resolve_exit(
                candles_1h, entry_idx, tp_price, sl_price, trade.direction,
                max_holding_hours=self.max_holding_hours,
                filled_time=filled_time,
            )

            if result in ("target", "stop_loss", "timeout"):
                resolved.append((trade, filled_time, exit_time, result, to_price))
            else:
                resolved.append((trade, filled_time, None, "pending", None))

        # ── Pass 2: capital-correct PnL settlement ───────────────────
        current_open_exit: Optional[datetime] = None

        for trade, filled_time, exit_time, result_str, to_price in resolved:
            if result_str == "cancelled":
                continue

            # Single-position enforcement
            if current_open_exit is not None and trade.entry_time < current_open_exit:
                self._account.cancel_position(trade, "已有持仓")
                continue

            # Compute invest_amount from capital at entry time
            self._account.open_position(trade)

            if result_str in ("target", "stop_loss", "timeout"):
                holding = 0
                # Use filled_time (actual 5m entry) for accurate holding duration
                ref = filled_time or trade.entry_time
                if exit_time and ref:
                    holding = int((exit_time - ref).total_seconds() / 3600)
                self._account.close_position(trade, result_str, exit_time, holding,
                                             timeout_exit_price=to_price)
                current_open_exit = exit_time
            else:
                self._account.mark_pending(trade)
                # Position is still open → block all subsequent trades
                current_open_exit = datetime.max.replace(tzinfo=timezone.utc)

    @staticmethod
    def _build_candle_index(candles) -> list[int]:
        """Build a sorted list of candle open_time timestamps (ms) for bisect lookups."""
        return [int(c.open_time.timestamp() * 1000) for c in candles]

    @staticmethod
    def _find_candle_idx(
        candles,
        dt: datetime,
        index: Optional[list[int]] = None,
    ) -> Optional[int]:
        """O(log n) search for the 1h candle at or after *dt*.

        Pass *index* (built via _build_candle_index) to reuse across calls.
        Falls back to a linear scan if *index* is not provided (backwards compat).
        """
        import bisect
        target_ms = int(dt.timestamp() * 1000)
        if index is not None:
            i = bisect.bisect_left(index, target_ms)
            return i if i < len(candles) else None
        # Fallback: linear scan (used when no index passed)
        for i, c in enumerate(candles):
            if int(c.open_time.timestamp() * 1000) >= target_ms:
                return i
        return None

    # ------------------------------------------------------------------
    # Result helpers
    # ------------------------------------------------------------------

    def _build_result(
        self,
        trades: list[AmplitudeTrade],
        duration: float,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
    ) -> RunResult:
        active   = [t for t in trades if t.result != "cancelled"]
        wins     = [t for t in active if t.result == "success" or (t.result == "timeout" and (t.profit_amount or 0) > 0)]
        losses   = [t for t in active if t.result == "failed" or (t.result == "timeout" and (t.profit_amount or 0) <= 0)]
        cancelled = [t for t in trades if t.result == "cancelled"]
        timeouts  = [t for t in active if t.result == "timeout"]
        closed   = wins + losses  # all trades with definitive PnL

        win_rate = len(wins) / len(active) if active else 0.0
        avg_hold = (
            sum(t.holding_hours or 0 for t in active) / len(active)
            if active else 0.0
        )

        # ── Risk-Adjusted ─────────────────────────────────────────────
        win_amounts  = [t.profit_amount for t in wins  if t.profit_amount is not None]
        loss_amounts = [t.profit_amount for t in losses if t.profit_amount is not None]
        total_win  = sum(win_amounts)
        total_loss = abs(sum(loss_amounts))
        profit_factor = total_win / total_loss if total_loss > 0 else float("inf")

        win_pcts  = [t.profit_pct for t in wins   if t.profit_pct is not None]
        loss_pcts = [t.profit_pct for t in losses if t.profit_pct is not None]
        avg_win_pct  = sum(win_pcts)  / len(win_pcts)  if win_pcts  else 0.0
        avg_loss_pct = sum(loss_pcts) / len(loss_pcts) if loss_pcts else 0.0
        rr_ratio = abs(avg_win_pct / avg_loss_pct) if avg_loss_pct != 0 else float("inf")

        closed_wr   = len(wins) / len(closed) if closed else 0.0
        expectancy  = closed_wr * avg_win_pct + (1 - closed_wr) * avg_loss_pct

        all_returns = win_pcts + loss_pcts
        if len(all_returns) > 1:
            mean_r = sum(all_returns) / len(all_returns)
            std_r  = statistics.stdev(all_returns)
            sharpe = mean_r / std_r if std_r > 0 else 0.0
        else:
            sharpe = 0.0

        # ── Time Efficiency ───────────────────────────────────────────
        signal_conv = len(active) / len(trades) * 100 if trades else 0.0

        total_hours   = (end - start).total_seconds() / 3600 if (start and end) else 0.0
        months        = total_hours / (24 * 30.44) if total_hours else 0.0
        trades_pm     = len(active) / months if months > 0 else 0.0

        avg_win_hold  = sum(t.holding_hours or 0 for t in wins)   / len(wins)   if wins   else 0.0
        avg_loss_hold = sum(t.holding_hours or 0 for t in losses) / len(losses) if losses else 0.0

        used_hours    = sum(t.holding_hours or 0 for t in active)
        cap_util      = used_hours / total_hours * 100 if total_hours > 0 else 0.0

        # ── Max Consecutive Losses ────────────────────────────────────
        max_consec = 0
        max_consec_pct = 0.0
        cur_streak = 0
        cur_streak_pct = 0.0
        # Sort closed trades chronologically by entry_time
        for t in sorted(active, key=lambda x: x.entry_time or datetime.min.replace(tzinfo=timezone.utc)):
            is_loss = t.result == "failed" or (t.result == "timeout" and (t.profit_amount or 0) <= 0)
            is_win  = t.result == "success" or (t.result == "timeout" and (t.profit_amount or 0) > 0)
            if is_loss:
                cur_streak     += 1
                cur_streak_pct += (t.profit_pct or 0.0)
                if cur_streak > max_consec:
                    max_consec     = cur_streak
                    max_consec_pct = cur_streak_pct
            elif is_win:
                cur_streak     = 0
                cur_streak_pct = 0.0

        # ── Long / Short Breakdown ────────────────────────────────────
        longs  = [t for t in active if t.direction == "long"]
        shorts = [t for t in active if t.direction == "short"]
        long_wins  = [t for t in longs  if t.result == "success"]
        short_wins = [t for t in shorts if t.result == "success"]
        long_wr  = len(long_wins)  / len(longs)  if longs  else 0.0
        short_wr = len(short_wins) / len(shorts) if shorts else 0.0

        # ── Level Breakdown ───────────────────────────────────────────
        level_names = sorted({t.level for t in active if t.level})
        level_stats: dict = {}
        for lv_name in level_names:
            lv_trades  = [t for t in active  if t.level == lv_name]
            lv_wins    = [t for t in lv_trades if t.result == "success"]
            lv_ret_pcts = [
                t.profit_pct for t in lv_trades
                if t.profit_pct is not None and t.result in ("success", "failed")
            ]
            level_stats[lv_name] = {
                "trades":   len(lv_trades),
                "wins":     len(lv_wins),
                "wr":       round(len(lv_wins) / len(lv_trades) * 100, 1) if lv_trades else 0.0,
                "avg_ret_pct": round(sum(lv_ret_pcts) / len(lv_ret_pcts), 1) if lv_ret_pcts else 0.0,
            }

        # ── Fees from Account ─────────────────────────────────────────
        total_fees_pct = round(self._account.total_fees_pct, 3)

        result = RunResult(
            trades=trades,
            initial_capital=self._account.initial_capital,
            final_capital=self._account.final_capital,
            total_return_pct=(
                (self._account.final_capital / self._account.initial_capital - 1) * 100
            ),
            win_rate=win_rate,
            total_signals=len(trades),
            active_trades=len(active),
            winning_trades=len(wins),
            losing_trades=len(losses),
            cancelled_trades=len(cancelled),
            avg_holding_hours=avg_hold,
            max_drawdown_pct=self._account.max_drawdown_pct(),
            execution_time=duration,
            # risk-adjusted
            profit_factor=round(profit_factor, 3) if math.isfinite(profit_factor) else 99.0,
            expectancy_pct=round(expectancy, 3),
            avg_win_pct=round(avg_win_pct, 3),
            avg_loss_pct=round(avg_loss_pct, 3),
            rr_ratio=round(rr_ratio, 3) if math.isfinite(rr_ratio) else 99.0,
            sharpe_ratio=round(sharpe, 3),
            # time efficiency
            trades_per_month=round(trades_pm, 2),
            avg_win_hold_h=round(avg_win_hold, 1),
            avg_loss_hold_h=round(avg_loss_hold, 1),
            capital_utilization_pct=round(cap_util, 2),
            signal_conversion_pct=round(signal_conv, 1),
            # drawdown quality
            max_consecutive_losses=max_consec,
            max_consec_loss_pct=round(max_consec_pct, 2),
            # direction breakdown
            long_trades=len(longs),
            short_trades=len(shorts),
            long_win_rate=round(long_wr * 100, 1),
            short_win_rate=round(short_wr * 100, 1),
            # level breakdown
            level_stats=level_stats,
            # fees
            total_fees_pct=total_fees_pct,
            # equity curve
            equity_curve=list(self._account.equity_curve),
        )

        if self.verbose:
            net_color = "✅" if result.total_return_pct >= 0 else "❌"
            inf_str   = lambda v: "∞" if v >= 99 else f"{v:.2f}"
            print("=" * 60)
            print(f"  Signals   : {result.total_signals}  (Active:{result.active_trades}  Cancelled:{result.cancelled_trades}  Conv:{result.signal_conversion_pct:.0f}%)")
            print(f"  Win Rate  : {result.win_rate*100:.1f}%  ({result.winning_trades}W / {result.losing_trades}L)  Long:{result.long_win_rate:.0f}%  Short:{result.short_win_rate:.0f}%")
            print(f"  Net PnL   : {net_color} ${result.final_capital - result.initial_capital:,.2f}  ({result.total_return_pct:+.2f}%)")
            print(f"  Fees      : -${self._account.total_fees_usd:,.2f}  (-{total_fees_pct:.2f}% of capital)")
            print(f"  Profit Fac: {inf_str(result.profit_factor)}   R:R={inf_str(result.rr_ratio)}   EV={result.expectancy_pct:+.2f}%/trade")
            print(f"  Sharpe    : {result.sharpe_ratio:.3f}")
            print(f"  MaxDD     : {result.max_drawdown_pct:.2f}%   Max Consec Loss: {result.max_consecutive_losses} ({result.max_consec_loss_pct:+.1f}%)")
            print(f"  Avg Hold  : {result.avg_holding_hours:.1f}h  (Wins:{result.avg_win_hold_h:.0f}h  Losses:{result.avg_loss_hold_h:.0f}h)")
            print(f"  Trades/Mo : {result.trades_per_month:.1f}   Cap.Util: {result.capital_utilization_pct:.1f}%")
            # Level breakdown table
            if result.level_stats:
                print(f"  {'─'*52}")
                print(f"  {'Level':<8}  {'Trades':>6}  {'WR%':>5}  {'AvgRet%':>8}")
                for lv_name, st in sorted(result.level_stats.items()):
                    print(f"  {lv_name:<8}  {st['trades']:>6}  {st['wr']:>5.1f}  {st['avg_ret_pct']:>+8.1f}")
            print(f"  Capital   : ${result.final_capital:,.2f}")
            print(f"  Time      : {result.execution_time:.1f}s")
            print("=" * 60)

        return result

    def _empty_result(self, t0: float) -> RunResult:
        return RunResult(
            trades=[], initial_capital=self._account.initial_capital,
            final_capital=self._account.initial_capital, total_return_pct=0.0,
            win_rate=0.0, total_signals=0, active_trades=0, winning_trades=0,
            losing_trades=0, cancelled_trades=0, avg_holding_hours=0.0,
            max_drawdown_pct=0.0, execution_time=time.perf_counter() - t0,
            # risk-adjusted
            profit_factor=0.0, expectancy_pct=0.0, avg_win_pct=0.0,
            avg_loss_pct=0.0, rr_ratio=0.0, sharpe_ratio=0.0,
            # time efficiency
            trades_per_month=0.0, avg_win_hold_h=0.0, avg_loss_hold_h=0.0,
            capital_utilization_pct=0.0, signal_conversion_pct=0.0,
            # drawdown quality
            max_consecutive_losses=0, max_consec_loss_pct=0.0,
            # direction
            long_trades=0, short_trades=0, long_win_rate=0.0, short_win_rate=0.0,
            # level breakdown & fees & equity
            level_stats={}, total_fees_pct=0.0, equity_curve=[],
        )

    # ------------------------------------------------------------------
    # CSV export
    # ------------------------------------------------------------------

    def export_csv(
        self,
        result: RunResult,
        output_dir: Path = Path("reports"),
        prefix: str = "btc_amplitude_v2",
    ) -> Path:
        """Write trade results to CSV file.

        Column order matches solr1.py output for cross-engine comparison.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = output_dir / f"{prefix}_{ts}.csv"

        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "信号ID",
                "信号时间",         # entry_time (signal trigger time)
                "挂单价格",         # entry_price (order price)
                "实际建仓价格",     # filled_time's close price (same as entry_price in engine_v2)
                "信号价格",         # base_price (consolidation base)
                "方向",             # direction
                "级别",             # level
                "目标(%)",          # target_pct
                "目标价格",         # target_price
                "杠杆",             # leverage
                "状态",             # status
                "结果",             # result
                "5分钟验证价格",    # exit_price (5m resolution price)
                "建仓时间",         # filled_time
                "平仓时间",         # exit_time
                "实际涨跌(%)",      # actual_pct
                "exit_reason",      # derived from result
                "盈亏(%)",          # profit_pct
                "盈亏金额",         # net_profit_amount
                "建仓前资金",       # capital before opening position
                "平仓后资金",       # capital after closing position
                "stop_loss_pct",
                "stop_loss_price",
                "建仓时长(小时)",   # holding_hours
                "预取消原因",       # cancellation reason (if cancelled)
            ])

            for i, t in enumerate(result.trades, 1):
                exit_reason = derive_exit_reason(t.result)

                cancel_reason = t.cancel_reason or ""

                writer.writerow([
                    f"signal_{i}",
                    t.entry_time.strftime("%Y-%m-%d %H:%M:%S") if t.entry_time else "",
                    t.entry_price,                                                          # 挂单价格
                    t.entry_price,                                                          # 实际建仓价格
                    t.base_price,                                                           # 信号价格
                    t.direction,
                    t.level,
                    t.target_pct,
                    round(t.target_price, 6) if t.target_price else "",
                    t.leverage,
                    t.status,
                    t.result,
                    round(t.exit_price, 6) if t.exit_price is not None else "",            # 5分钟验证价格
                    t.filled_time.strftime("%Y-%m-%d %H:%M:%S") if t.filled_time else "",  # 建仓时间
                    t.exit_time.strftime("%Y-%m-%d %H:%M:%S") if t.exit_time else "",      # 平仓时间
                    round(t.actual_pct, 4) if t.actual_pct else "",                        # 实际涨跌(%)
                    exit_reason,
                    round(t.profit_pct, 4),                                                 # 盈亏(%)
                    round(t.profit_amount, 4),                                              # 盈亏金额
                    round(t.capital_before, 4) if t.capital_before else "",                   # 建仓前资金
                    round(t.capital_after, 4) if t.capital_after else "",                     # 平仓后资金
                    t.stop_loss_pct,
                    round(t.stop_loss_price, 6) if t.stop_loss_price else "",
                    t.holding_hours or "",
                    cancel_reason,
                ])
        return csv_path

