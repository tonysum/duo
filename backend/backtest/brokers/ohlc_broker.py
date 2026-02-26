"""OHLCBroker — bar-level TP/SL checking using High/Low of each bar."""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from ..core.broker import Broker, FillResult
from ..core.order import Trade

if TYPE_CHECKING:
    from ..core.bar import Bar
    from ..core.order import Order


class OHLCBroker(Broker):
    """Realistic TP/SL broker using the bar's high/low range.

    Fill logic
    ----------
    - **Market order**: fills at ``next_bar.open`` (assumes execution at
      next candle's open to avoid look-ahead bias). Falls back to
      ``bar.close`` if ``next_bar`` is None (last bar).
    - **Limit order**: fills at ``order.price`` if the bar touches it
      (``bar.low <= price <= bar.high``).
    - **Stop order**: fills at ``order.price`` if the bar crosses it.

    TP/SL check
    -----------
    Uses ``bar.high / bar.low`` to determine if either level was hit.
    When both are hit in the same bar, uses a heuristic:
    - If ``bar.open`` is closer to TP → assume TP hit first.
    - Otherwise SL first.
    """

    def __init__(
        self,
        commission_rate: float = 0.001,   # 0.1% default (crypto taker)
        slippage_pct: float    = 0.0005,  # 0.05%
    ) -> None:
        self._comm = commission_rate
        self._slip = slippage_pct

    # ------------------------------------------------------------------
    # Broker interface
    # ------------------------------------------------------------------

    def try_fill(
        self,
        order: "Order",
        bar:   "Bar",
        next_bar: "Bar | None",
    ) -> FillResult:
        order_type = order.order_type

        if order_type == "market":
            fill_price = next_bar.open if next_bar else bar.close
            fill_price *= (1 + self._slip) if order.side == "long" else (1 - self._slip)
            fill_time  = (next_bar or bar).timestamp
            comm = fill_price * self._comm
            return FillResult(filled=True, fill_price=fill_price,
                              fill_time=fill_time, commission=comm)

        elif order_type == "limit":
            # Check if bar touches the limit price
            if order.price is None:
                return FillResult(filled=False)
            touched = bar.low <= order.price <= bar.high
            if touched:
                fill_price = order.price * (1 + self._slip if order.side == "long" else 1 - self._slip)
                comm = fill_price * self._comm
                return FillResult(filled=True, fill_price=fill_price,
                                  fill_time=bar.timestamp, commission=comm)
            return FillResult(filled=False)

        elif order_type == "stop":
            if order.price is None:
                return FillResult(filled=False)
            if order.side == "long" and bar.high >= order.price:
                fill_price = order.price * (1 + self._slip)
                comm = fill_price * self._comm
                return FillResult(filled=True, fill_price=fill_price,
                                  fill_time=bar.timestamp, commission=comm)
            if order.side == "short" and bar.low <= order.price:
                fill_price = order.price * (1 - self._slip)
                comm = fill_price * self._comm
                return FillResult(filled=True, fill_price=fill_price,
                                  fill_time=bar.timestamp, commission=comm)
            return FillResult(filled=False)

        return FillResult(filled=False)

    def check_exits(
        self,
        open_trades: list["Trade"],
        bar:         "Bar",
    ) -> list[tuple["Trade", str, float]]:
        exits = []
        for trade in open_trades:
            tp = getattr(trade, "take_profit", None)
            sl = getattr(trade, "stop_loss", None)

            hit_tp = tp is not None and (
                (trade.side == "long"  and bar.high >= tp) or
                (trade.side == "short" and bar.low  <= tp)
            )
            hit_sl = sl is not None and (
                (trade.side == "long"  and bar.low  <= sl) or
                (trade.side == "short" and bar.high >= sl)
            )

            if hit_tp and hit_sl:
                # Heuristic: whichever level bar.open is closer to hit first
                dist_tp = abs(bar.open - tp)
                dist_sl = abs(bar.open - sl)
                if dist_tp <= dist_sl:
                    exits.append((trade, "tp", tp))
                else:
                    exits.append((trade, "sl", sl))
            elif hit_tp:
                exits.append((trade, "tp", tp))
            elif hit_sl:
                exits.append((trade, "sl", sl))

        return exits
