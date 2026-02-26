"""Delta-Neutral Funding Rate Arbitrage Strategy.

True funding rate arbitrage using Delta-neutral hedging:
- Spot BUY + Perpetual SHORT (forward arb, when funding rate > 0)
- This creates a market-neutral position that earns funding payments

The position is Delta-neutral: spot gains offset perp losses (and vice versa).
Profit comes purely from funding rate payments collected every 8 hours.

Only implements forward arbitrage (rate > 0) since reverse arb requires
borrowing/shorting spot, which is complex and costly in practice.

This module does NOT use the standard BacktestEngine / BaseStrategy pipeline.
It is used exclusively by FundingArbEngine (backend/backtest/funding_arb_engine.py).
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional


@dataclass
class ArbPosition:
    """A single Delta-neutral arbitrage position (spot + perp legs).

    Forward arb: BUY spot + SHORT perp
    When funding rate > 0, short side (us) collects from long side.
    """

    symbol: str
    spot_entry_price: Decimal       # Spot buy price
    perp_entry_price: Decimal       # Perp short entry price
    position_value: Decimal         # Notional value of each leg
    entry_time: datetime
    entry_basis: Decimal            # perp_price - spot_price at entry
    funding_payments: list[float] = field(default_factory=list)
    periods_held: int = 0           # Number of 8h settlement periods

    @property
    def total_funding_collected(self) -> float:
        """Total funding payments collected."""
        return sum(self.funding_payments)


@dataclass
class ArbTradeRecord:
    """Closed arbitrage trade record for reporting."""

    symbol: str
    entry_time: datetime
    exit_time: datetime
    spot_entry_price: Decimal
    perp_entry_price: Decimal
    spot_exit_price: Decimal
    perp_exit_price: Decimal
    position_value: Decimal
    periods_held: int
    total_funding: float            # Sum of all funding payments
    basis_pnl: float                # PnL from basis change (spot + perp legs)
    spot_pnl: float                 # Spot leg PnL
    perp_pnl: float                 # Perp leg PnL
    commission: float               # Total commission paid (entry + exit)
    net_pnl: float                  # Final PnL after all costs
    exit_reason: str
    entry_avg_rate: float           # Average rate at entry
    exit_avg_rate: float            # Average rate at exit


class FundingArbStrategy:
    """Delta-neutral funding rate arbitrage strategy logic.

    NOT a BaseStrategy subclass — this strategy doesn't use the standard
    on_candle → Signal flow. It needs dual-leg position tracking and
    8h settlement cycle logic, which the standard BacktestEngine can't handle.

    Used exclusively by FundingArbEngine.

    Entry: avg funding rate over last N periods > entry_rate_threshold
    Exit:
      - Rate normalization (avg rate < exit_rate_threshold)
      - Max hold periods reached
      - Basis spread blow-up (hedging becomes risky)
    """

    def __init__(
        self,
        entry_rate_threshold: float = 0.001,     # 0.1% per 8h
        exit_rate_threshold: float = 0.0003,      # 0.03% per 8h
        max_hold_periods: int = 30,               # ~10 days
        basis_spread_limit: float = 0.02,         # 2% basis divergence → exit
        lookback_periods: int = 3,                # Periods to average for entry/exit
        commission_rate: float = 0.0004,          # 0.04% taker fee per side
    ):
        self.entry_rate_threshold = entry_rate_threshold
        self.exit_rate_threshold = exit_rate_threshold
        self.max_hold_periods = max_hold_periods
        self.basis_spread_limit = basis_spread_limit
        self.lookback_periods = lookback_periods
        self.commission_rate = commission_rate

    def should_enter(
        self,
        avg_rate: float,
        current_rate: float,
    ) -> bool:
        """Check if we should open a new arb position.

        Only forward arb: rate must be positive and at or above threshold.
        Uses >= so threshold=0.0001 matches rate=0.0001 exactly.
        """
        if avg_rate <= 0:
            return False
        return avg_rate >= self.entry_rate_threshold

    def should_exit(
        self,
        position: ArbPosition,
        avg_rate: float,
        current_rate: float,
        spot_price: Decimal,
        perp_price: Decimal,
    ) -> Optional[str]:
        """Check if we should close the arb position.

        Returns exit reason string, or None to hold.
        """
        # 1. Max hold periods
        if position.periods_held >= self.max_hold_periods:
            return "max_hold"

        # 2. Funding rate normalized (not profitable anymore)
        if avg_rate < self.exit_rate_threshold:
            return "rate_normalized"

        # 3. Basis spread blow-up (hedging risk)
        if spot_price > 0:
            current_basis_pct = float(
                abs(perp_price - spot_price) / spot_price
            )
            entry_basis_pct = float(
                abs(position.entry_basis) / position.spot_entry_price
            )
            basis_change = abs(current_basis_pct - entry_basis_pct)
            if basis_change > self.basis_spread_limit:
                return "basis_blowup"

        return None

    def calculate_funding_payment(
        self,
        position_value: Decimal,
        funding_rate: float,
    ) -> float:
        """Calculate funding payment for one settlement period.

        For forward arb (short perp), positive rate means we collect.
        Payment = position_value × funding_rate
        """
        return float(position_value) * funding_rate

    def calculate_entry_commission(self, position_value: Decimal) -> float:
        """Commission for opening both legs (spot buy + perp short)."""
        return float(position_value) * self.commission_rate * 2

    def calculate_exit_commission(self, position_value: Decimal) -> float:
        """Commission for closing both legs (spot sell + perp close)."""
        return float(position_value) * self.commission_rate * 2

    @property
    def name(self) -> str:
        return f"Delta-Neutral Funding Arb ({self.entry_rate_threshold*100:.2f}%)"

    @property
    def description(self) -> str:
        return (
            f"Delta-neutral funding rate arbitrage: "
            f"entry at >{self.entry_rate_threshold*100:.2f}% avg rate, "
            f"exit at <{self.exit_rate_threshold*100:.2f}% avg rate, "
            f"max hold {self.max_hold_periods} periods, "
            f"basis limit {self.basis_spread_limit*100:.1f}%"
        )
