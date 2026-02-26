"""Order and Trade data types."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

Side      = Literal["long", "short"]
OrderType = Literal["market", "limit", "stop"]
TradeStatus = Literal["open", "closed", "cancelled"]


@dataclass
class Order:
    """Signal emitted by a Strategy.

    The engine/broker will attempt to fill this order on the next
    available bar (or within the current bar for market orders).

    Parameters
    ----------
    symbol:
        Ticker, e.g. "ETHUSDT" or "AAPL".
    side:
        "long" (buy) or "short" (sell / short-sell).
    size_pct:
        Fraction of current available cash to commit, 0 < size_pct <= 1.0.
        The broker converts this to a concrete position size.
    order_type:
        "market" fills at next open; "limit" / "stop" need *price*.
    price:
        Required for limit/stop orders.
    take_profit:
        Optional absolute price for TP. None = no TP order.
    stop_loss:
        Optional absolute price for SL. None = no SL order.
    tag:
        Free-form label for analysis, e.g. "signal:surge" or "wf:week3".
    expires_bars:
        Auto-cancel if not filled within N bars. None = never expires.
    """

    symbol:      str
    side:        Side
    size_pct:    float          = 0.1            # fraction of available cash
    order_type:  OrderType      = "market"
    price:       float | None   = None           # limit / stop price
    take_profit: float | None   = None
    stop_loss:   float | None   = None
    leverage:    int            = 1              # contract leverage (1 = spot)
    tag:         str            = ""
    expires_bars: int | None    = None

    def __post_init__(self) -> None:
        if self.side not in ("long", "short"):
            raise ValueError(f"side must be 'long' or 'short', got {self.side!r}")
        if not 0 < self.size_pct <= 1.0:
            raise ValueError(f"size_pct must be in (0, 1], got {self.size_pct}")
        if self.order_type != "market" and self.price is None:
            raise ValueError(f"order_type={self.order_type!r} requires a price")
        if self.leverage < 1:
            raise ValueError(f"leverage must be >= 1, got {self.leverage}")



@dataclass
class Trade:
    """A filled position tracked by the engine.

    Created by the broker when an Order is filled; updated when closed.
    Strategies receive read-only copies via AccountView.open_trades.
    """

    id:          str      = field(default_factory=lambda: str(uuid.uuid4())[:8])
    symbol:      str      = ""
    side:        Side     = "long"
    entry_time:  datetime | None = None
    entry_price: float    = 0.0
    size:        float    = 0.0    # nominal position size (units of the asset)
    invest:      float    = 0.0    # cash committed (margin)
    leverage:    int      = 1      # contract leverage (1 = spot/no leverage)
    tag:         str      = ""

    # TP / SL levels (set by the order; monitored by the broker each bar)
    take_profit: float | None = None
    stop_loss:   float | None = None

    # Filled after close
    exit_time:   datetime | None = None
    exit_price:  float | None    = None
    pnl:         float | None    = None   # net PnL after fees
    pnl_pct:     float | None    = None   # pnl / invest * 100
    status:      TradeStatus     = "open"
    exit_reason: str             = ""     # "tp" | "sl" | "signal" | "eob" | "manual"

    # Fees
    commission:  float    = 0.0
    slippage:    float    = 0.0


    def holding_hours(self) -> float | None:
        if self.entry_time and self.exit_time:
            return (self.exit_time - self.entry_time).total_seconds() / 3600
        return None

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    @property
    def is_winner(self) -> bool:
        return (self.pnl or 0) > 0
