"""Account and AccountView — capital management, asset-class agnostic."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .order import Trade, Order


@dataclass(frozen=True)
class AccountView:
    """Read-only snapshot of the account, passed to Strategy.on_bar().

    Strategies must not mutate this object; they communicate intentions
    via the Order list returned from on_bar().
    """

    equity:         float           # total equity (cash + open position value)
    cash:           float           # available cash for new positions
    open_trades:    tuple[Trade, ...] = field(default_factory=tuple)
    closed_trades:  tuple[Trade, ...] = field(default_factory=tuple)

    def position(self, symbol: str) -> Trade | None:
        """Return current open position for *symbol*, or None if flat."""
        for t in self.open_trades:
            if t.symbol == symbol:
                return t
        return None

    def has_position(self, symbol: str) -> bool:
        return self.position(symbol) is not None

    @property
    def n_open(self) -> int:
        return len(self.open_trades)


class Account:
    """Mutable capital ledger, managed exclusively by BacktestEngine.

    Strategies never touch this directly; they only see AccountView snapshots.
    """

    def __init__(
        self,
        initial_capital: float,
        commission_rate: float = 0.001,   # 0.1% per side
        slippage_pct: float   = 0.0005,   # 0.05%
    ) -> None:
        self._initial = initial_capital
        self._cash    = initial_capital
        self._commission_rate = commission_rate
        self._slippage_pct    = slippage_pct

        self._open_trades:   list[Trade] = []
        self._closed_trades: list[Trade] = []
        self._equity_curve:  list[tuple[datetime, float]] = []

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    @property
    def cash(self) -> float:
        return self._cash

    @property
    def initial_capital(self) -> float:
        return self._initial

    @property
    def open_trades(self) -> list[Trade]:
        return list(self._open_trades)

    @property
    def closed_trades(self) -> list[Trade]:
        return list(self._closed_trades)

    @property
    def equity(self) -> float:
        """Cash + unrealised mark-to-market value of open positions."""
        return self._cash + sum(t.invest for t in self._open_trades)

    def has_position(self, symbol: str) -> bool:
        """Return True if there is an open trade for *symbol*."""
        return any(t.symbol == symbol for t in self._open_trades)

    def snapshot(self) -> AccountView:
        return AccountView(
            equity=self.equity,
            cash=self._cash,
            open_trades=tuple(self._open_trades),
            closed_trades=tuple(self._closed_trades),
        )

    # ------------------------------------------------------------------
    # Mutations (called by engine/broker only)
    # ------------------------------------------------------------------

    def open_position(self, trade: Trade) -> None:
        """Register a newly filled trade; lock margin (no cash fee yet).

        Fees are settled once at close, matching engine_v2's two-pass approach.
        """
        invest = trade.invest or 0.0
        self._cash -= invest          # lock margin only
        self._open_trades.append(trade)

    def close_position(
        self,
        trade: Trade,
        exit_time: datetime,
        exit_price: float,
        reason: str = "",
    ) -> None:
        """Settle a closed trade; return margin + net PnL to cash.

        PnL formula (matches engine_v2 calculate_profit + fee model):
            long:  gross = invest × leverage × (exit - entry) / entry
            short: gross = invest × leverage × (entry - exit) / entry
            fees  = invest × (commission_rate + slippage_pct) × 2   # round-trip
            net   = gross - fees
        """
        if trade not in self._open_trades:
            return

        leverage = getattr(trade, "leverage", 1) or 1

        if trade.entry_price and trade.entry_price > 0:
            price_chg_pct = (exit_price - trade.entry_price) / trade.entry_price
            if trade.side == "long":
                gross_pnl = trade.invest * leverage * price_chg_pct
            else:  # short
                gross_pnl = trade.invest * leverage * (-price_chg_pct)
        else:
            gross_pnl = 0.0

        # Round-trip fee: entry + exit, each (commission + slippage)
        fee_rate_rt = (self._commission_rate + self._slippage_pct) * 2
        fees        = trade.invest * fee_rate_rt
        net_pnl     = gross_pnl - fees

        trade.commission  = fees             # total fees paid (for CSV)
        trade.exit_time   = exit_time
        trade.exit_price  = exit_price
        trade.pnl         = net_pnl
        trade.pnl_pct     = net_pnl / trade.invest * 100 if trade.invest else 0.0
        trade.status      = "closed"
        trade.exit_reason = reason

        # Return margin + net PnL to cash
        self._cash += trade.invest + net_pnl
        self._open_trades.remove(trade)
        self._closed_trades.append(trade)
        self._equity_curve.append((exit_time, self.equity))

    def record_equity(self, timestamp: datetime, price: float) -> None:
        """Record equity snapshot at bar close (for equity curve)."""
        self._equity_curve.append((timestamp, self.equity))

    @property
    def equity_curve(self) -> list[tuple[datetime, float]]:
        return list(self._equity_curve)

    # ------------------------------------------------------------------
    # Convenience wrappers (used by PortfolioEngine & tests)
    # ------------------------------------------------------------------

    def open_trade(
        self,
        order:  Order,
        fill:   "FillResult",
        invest: float | None = None,
    ) -> "Trade | None":
        """Create a Trade from a filled Order and register it.

        Returns the new Trade, or None if there is not enough cash.
        *invest* overrides size_pct-based allocation.

        Fee model: commission + slippage are recorded on the trade object
        but NOT deducted from cash here.  They are settled together with
        PnL in close_position() — the same approach used by open_position().
        """
        from .broker import FillResult  # avoid circular at module level
        from .order import Trade

        if invest is None:
            raise ValueError("invest must be provided when calling open_trade")

        alloc = min(invest, self._cash)
        if alloc <= 0:
            return None

        size = alloc / fill.fill_price if fill.fill_price else 0.0

        trade = Trade(
            symbol      = order.symbol,
            side        = order.side,
            entry_time  = fill.fill_time,
            entry_price = fill.fill_price,
            size        = size,
            invest      = alloc,
            commission  = (fill.commission or 0.0),   # broker-side fill commission only
            slippage    = 0.0,
            tag         = order.tag,
            take_profit = order.take_profit,
            stop_loss   = order.stop_loss,
        )
        # Lock margin only — round-trip fees are settled in close_position()
        # to match the open_position() path and avoid double-counting.
        self._cash -= alloc
        self._open_trades.append(trade)
        return trade

    def close_trade(
        self,
        trade:      "Trade",
        exit_price: float,
        reason:     str     = "",
        exit_time:  datetime | None = None,
    ) -> None:
        """Close an open trade returned by open_trade().

        Acts as a thin wrapper around close_position() so either name works.
        """
        ts = exit_time or trade.entry_time
        self.close_position(trade, ts, exit_price, reason)  # type: ignore[arg-type]

    def view(self) -> AccountView:
        """Alias for snapshot() — used by PortfolioEngine."""
        return self.snapshot()

