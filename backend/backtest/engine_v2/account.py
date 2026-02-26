"""Account — capital and PnL management for engine_v2.

Tracks:
  - Running capital (compound)
  - Per-trade invest_amount computed from capital-at-entry-time
  - Equity curve for drawdown calculation
  - Single-position enforcement (only one open trade at a time)
  - Trading fees: commission + slippage deducted from each trade's profit
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .strategies import AmplitudeTrade

# Default fee assumptions (Binance/OKX contract tier)
DEFAULT_COMMISSION_RATE = 0.0005   # 0.05% per side (maker/taker average)
DEFAULT_SLIPPAGE_PCT    = 0.0005   # 0.05% market impact per side


class Account:
    """Manages capital, positions and PnL settlement.

    Capital rule (real-trading fidelity):
        capital_at_entry = initial_capital + sum of profits from all trades
        that EXITED before this trade's entry_time.
        This prevents double-counting capital from concurrent positions.

    Fee modeling:
        Each trade incurs entry + exit fees:
          fee_per_trade = invest_amount * (commission_rate + slippage_pct) * 2
        These are subtracted from the trade's gross profit.

    Args:
        initial_capital:  Starting capital in USD.
        strategy:         Strategy instance (for invest_amount / calculate_profit).
        commission_rate:  Per-side commission (default 0.05%).
        slippage_pct:     Per-side slippage estimate (default 0.05%).
    """

    def __init__(
        self,
        initial_capital: float,
        strategy,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
    ) -> None:
        self._initial_capital = initial_capital
        self._strategy = strategy
        self._commission_rate = commission_rate
        self._slippage_pct = slippage_pct

        # (exit_time, profit_amount) for all settled trades — profit is NET of fees
        self._completed_exits: list[tuple[datetime, float]] = []

        # Accumulated fees (absolute USD)
        self._total_fees_usd: float = 0.0

        # exit_time of the currently open position (None = no open position)
        self._current_open_exit: Optional[datetime] = None

        # Equity curve: list of (time, capital) snapshots
        self._equity_curve: list[tuple[datetime, float]] = []

        # O(log n) capital lookup: running cumulative total + sorted snapshot list
        # _capital_snapshots: [(exit_time, cumulative_capital)] sorted by exit_time
        # _snapshot_times:    [exit_time, ...]  — parallel list for bisect (no per-call rebuild)
        self._running_capital: float = initial_capital
        self._capital_snapshots: list[tuple[datetime, float]] = []
        self._snapshot_times: list[datetime] = []  # kept in sync with _capital_snapshots

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    @property
    def initial_capital(self) -> float:
        return self._initial_capital

    @property
    def final_capital(self) -> float:
        return self._running_capital

    @property
    def equity_curve(self) -> list[tuple[datetime, float]]:
        return self._equity_curve

    @property
    def total_fees_usd(self) -> float:
        """Total fees paid (commission + slippage) across all settled trades."""
        return self._total_fees_usd

    @property
    def total_fees_pct(self) -> float:
        """Total fees as % of initial capital."""
        if self._initial_capital == 0:
            return 0.0
        return self._total_fees_usd / self._initial_capital * 100

    def has_open_position(self, at_time: datetime) -> bool:
        """True if a position opened before *at_time* hasn't closed yet."""
        return (
            self._current_open_exit is not None
            and at_time < self._current_open_exit
        )

    def capital_at(self, entry_time: datetime) -> float:
        """Capital available at *entry_time* — O(log n) via sorted parallel time list."""
        import bisect
        if not self._snapshot_times:
            return self._initial_capital
        idx = bisect.bisect_right(self._snapshot_times, entry_time) - 1
        if idx < 0:
            return self._initial_capital
        return self._capital_snapshots[idx][1]

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def open_position(self, trade: AmplitudeTrade) -> None:
        """Record that *trade* has been filled and is now open.

        Sets trade.invest_amount and trade.position_size based on
        capital at trade.entry_time.
        """
        lv = self._strategy.level_map[trade.level]
        cap = self.capital_at(trade.entry_time)
        invest = self._strategy.invest_amount(cap, trade.level)

        trade.capital_before = cap                   # 建仓前资金
        trade.invest_amount = invest
        trade.position_size = invest * lv.leverage

    def close_position(
        self,
        trade: AmplitudeTrade,
        result: str,               # "target" | "stop_loss" | "timeout"
        exit_time: Optional[datetime],
        holding_hours: int,
        timeout_exit_price: Optional[float] = None,
    ) -> None:
        """Settle *trade* and update capital.

        Gross profit is computed by strategy, then round-trip fees are deducted:
            net_profit = gross_profit - invest_amount * (commission + slippage) * 2

        For timeout: PnL is based on actual price change at the timeout candle,
        not fixed TP/SL percentages.

        Args:
            trade:         The trade being closed.
            result:        "target", "stop_loss", or "timeout".
            exit_time:     When the position closed.
            holding_hours: Integer hours held.
            timeout_exit_price: Market close price at timeout (only for timeout).
        """
        lv = self._strategy.level_map[trade.level]

        # Round-trip fee: entry + exit, each side commission + slippage
        fee_rate_rt = (self._commission_rate + self._slippage_pct) * 2
        fees = trade.invest_amount * fee_rate_rt

        if result == "timeout" and timeout_exit_price is not None:
            # Actual price change → PnL
            if trade.direction == "long":
                actual_pct = (timeout_exit_price - trade.entry_price) / trade.entry_price * 100
            else:
                actual_pct = (trade.entry_price - timeout_exit_price) / trade.entry_price * 100
            trade.profit_pct = actual_pct * lv.leverage
            trade.exit_price = timeout_exit_price
            trade.result = "timeout"
            trade.actual_pct = actual_pct
            gross_profit = trade.invest_amount * trade.profit_pct / 100
        elif result == "target":
            gross_profit = self._strategy.calculate_profit(
                trade.invest_amount, result, trade.level
            )
            trade.result = "success"
            trade.profit_pct = lv.take_profit_pct * lv.leverage
            trade.exit_price = trade.target_price
        else:
            gross_profit = self._strategy.calculate_profit(
                trade.invest_amount, result, trade.level
            )
            trade.result = "failed"
            trade.profit_pct = -(lv.stop_loss_pct * lv.leverage)
            trade.exit_price = trade.stop_loss_price

        net_profit = gross_profit - fees

        self._total_fees_usd += fees

        # Update trade record
        trade.exit_time = exit_time
        trade.holding_hours = holding_hours
        trade.profit_amount = net_profit          # NET of fees

        # Commit to ledger — update running capital O(1)
        settled_time = exit_time or trade.entry_time
        self._completed_exits.append((settled_time, net_profit))
        self._running_capital += net_profit
        self._capital_snapshots.append((settled_time, self._running_capital))
        self._snapshot_times.append(settled_time)          # parallel list for bisect
        self._current_open_exit = exit_time
        self._equity_curve.append((settled_time, self._running_capital))

        trade.capital_after = self._running_capital  # set AFTER update

    def cancel_position(self, trade: AmplitudeTrade, reason: str = "") -> None:
        """Mark *trade* as cancelled (no capital effect)."""
        trade.status = "cancelled"
        trade.result = "cancelled"
        trade.cancel_reason = reason
        trade.exit_time = trade.entry_time

    def mark_pending(self, trade: AmplitudeTrade) -> None:
        """Mark *trade* as still-open at end of backtest window."""
        trade.result = "pending"
        trade.capital_after = self.capital_at(trade.entry_time)
        self._current_open_exit = None   # treat as open indefinitely

    # ------------------------------------------------------------------
    # Metrics helpers
    # ------------------------------------------------------------------

    def max_drawdown_pct(self) -> float:
        """Maximum peak-to-trough drawdown over the equity curve."""
        if not self._equity_curve:
            return 0.0
        peak = self._initial_capital
        max_dd = 0.0
        for _, eq in self._equity_curve:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100 if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
        return max_dd
