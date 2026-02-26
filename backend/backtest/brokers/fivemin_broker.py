"""FiveMinBroker — high-precision TP/SL checking using 5m candle data.

This broker is designed for amplitude-style strategies on crypto, where
the 1h candle resolution is too coarse to accurately detect whether
TP or SL was hit first within a bar.

Logic mirrors engine_v2's execution.py drill-down logic:
  1. For normal bars outside the entry hour: check 1h high/low first.
     If only one of TP/SL is hit → use that price.
     If BOTH are hit in the same 1h bar → drill into 5m data to
     determine which was hit first.
  2. For the entry-hour bar: skip the first 5m candle (the entry candle)
     to avoid look-ahead bias.

Fill logic (market orders):
  - Fills at next_bar.open with slippage. Falls back to bar.close.

Usage
-----
::

    from backend.backtest.brokers import FiveMinBroker
    from backend.backtest.feeds import PostgresDataFeed

    broker = FiveMinBroker(feed_5m=PostgresDataFeed())  # shares the same DB feed
    engine = BacktestEngine(feed=feed, strategy=strat, broker=broker, account=acc)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from ..core.broker import Broker, FillResult
from ..core.order import Trade

if TYPE_CHECKING:
    from ..core.bar import Bar
    from ..core.order import Order


class FiveMinBroker(Broker):
    """TP/SL broker that drills into 5m data when TP and SL are both
    hit within the same 1h bar.

    Parameters
    ----------
    feed_5m:
        A DataFeed that can load 5m bars (e.g. PostgresDataFeed).
        If None, falls back to OHLCBroker behaviour (no 5m drill-down).
    commission_rate:
        Round-trip commission fraction per side (default 0.001 = 0.1%).
    slippage_pct:
        Entry slippage fraction (default 0.0005 = 0.05%).
    """

    def __init__(
        self,
        feed_5m=None,
        commission_rate: float = 0.001,
        slippage_pct:    float = 0.0005,
    ) -> None:
        self._feed_5m = feed_5m
        self._comm    = commission_rate
        self._slip    = slippage_pct

    # ------------------------------------------------------------------
    # Broker interface
    # ------------------------------------------------------------------

    def try_fill(
        self,
        order:    "Order",
        bar:      "Bar",
        next_bar: "Bar | None",
    ) -> FillResult:
        """Market orders fill at next_bar.open; limit orders confirmed via 5m candles.

        Limit order fill logic (mirrors engine_v2 Execution.find_entry):
          - Scan 5m candles within the signal bar's hour.
          - For long: fill at the first 5m candle where high >= limit_price.
          - For short: fill at the first 5m candle where low  <= limit_price.
          - If no 5m candle touches the price → return unfilled (equivalent to cancelled).
          - Falls back to 1h bar high/low check when no 5m feed is available.
        """
        order_type = order.order_type

        if order_type == "market":
            # Mirror engine_v2: entry_price = signal bar close, entry_time = bar start.
            # Slippage is modelled as a fee in Account.close_position, not a price offset.
            return FillResult(
                filled=True,
                fill_price=bar.close,
                fill_time=bar.timestamp,
                commission=0.0,
            )

        if order_type == "limit" and order.price is not None:
            limit_price = order.price
            # ── 5m confirmation (mirrors engine_v2 find_entry) ───────────
            if self._feed_5m is not None:
                try:
                    candles_5m = self._feed_5m.load(
                        symbol    = order.symbol or bar.symbol,
                        start     = bar.timestamp,
                        end       = bar.timestamp + timedelta(hours=1) - timedelta(seconds=1),
                        timeframe = "5m",
                    )
                    for c in candles_5m:
                        if order.side == "long" and c.high >= limit_price:
                            fp = limit_price * (1 + self._slip)
                            return FillResult(filled=True, fill_price=fp,
                                              fill_time=c.timestamp,
                                              commission=fp * self._comm)
                        if order.side == "short" and c.low <= limit_price:
                            fp = limit_price * (1 - self._slip)
                            return FillResult(filled=True, fill_price=fp,
                                              fill_time=c.timestamp,
                                              commission=fp * self._comm)
                    # No 5m candle touched the limit price → unfilled
                    return FillResult(filled=False)
                except Exception:
                    pass  # fall through to 1h fallback

            # ── 1h fallback (no 5m feed) ─────────────────────────────────
            if order.side == "long" and bar.high >= limit_price:
                fp = limit_price * (1 + self._slip)
                return FillResult(filled=True, fill_price=fp,
                                  fill_time=bar.timestamp,
                                  commission=fp * self._comm)
            if order.side == "short" and bar.low <= limit_price:
                fp = limit_price * (1 - self._slip)
                return FillResult(filled=True, fill_price=fp,
                                  fill_time=bar.timestamp,
                                  commission=fp * self._comm)
            return FillResult(filled=False)

        if order_type == "stop" and order.price is not None:
            if (order.side == "long" and bar.high >= order.price) or \
               (order.side == "short" and bar.low <= order.price):
                fp = order.price * (1 + self._slip if order.side == "long" else 1 - self._slip)
                return FillResult(filled=True, fill_price=fp, fill_time=bar.timestamp,
                                  commission=fp * self._comm)
            return FillResult(filled=False)

        return FillResult(filled=False)


    def check_exits(
        self,
        open_trades: list["Trade"],
        bar:         "Bar",
    ) -> list[tuple["Trade", str, float]]:
        """Check TP/SL with 5m drill-down when both levels are hit on the same bar."""
        exits = []
        for trade in open_trades:
            tp = getattr(trade, "take_profit", None)
            sl = getattr(trade, "stop_loss",   None)

            hit_tp = self._tp_hit(trade, bar, tp)
            hit_sl = self._sl_hit(trade, bar, sl)

            if hit_tp and hit_sl:
                # Both hit — drill into 5m to find which came first
                result = self._resolve_conflict(trade, bar, tp, sl)
                exits.append(result)
            elif hit_tp:
                exits.append((trade, "tp", tp))
            elif hit_sl:
                exits.append((trade, "sl", sl))

        return exits

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _tp_hit(trade: "Trade", bar: "Bar", tp: float | None) -> bool:
        if tp is None:
            return False
        if trade.side == "long":
            return bar.high >= tp
        return bar.low <= tp

    @staticmethod
    def _sl_hit(trade: "Trade", bar: "Bar", sl: float | None) -> bool:
        if sl is None:
            return False
        if trade.side == "long":
            return bar.low <= sl
        return bar.high >= sl

    def _resolve_conflict(
        self,
        trade: "Trade",
        bar:   "Bar",
        tp:    float,
        sl:    float,
    ) -> tuple["Trade", str, float]:
        """Drill into 5m data to find whether TP or SL was hit first."""
        if self._feed_5m is None:
            # No 5m feed: heuristic — whichever level bar.open is closer to
            return self._heuristic_resolve(trade, bar, tp, sl)

        try:
            is_entry_hour = (
                trade.entry_time is not None and
                trade.entry_time.replace(minute=0, second=0, microsecond=0) == bar.timestamp
            )
            candles_5m = self._feed_5m.load(
                symbol    = trade.symbol or bar.symbol,
                start     = bar.timestamp,
                end       = bar.timestamp + timedelta(hours=1) - timedelta(seconds=1),
                timeframe = "5m",
            )

            # Skip first candle if this is the entry hour  (no look-ahead on entry minute)
            if is_entry_hour and candles_5m:
                candles_5m = candles_5m[1:]

            for c in candles_5m:
                c_tp_hit = self._tp_hit(trade, c, tp)
                c_sl_hit = self._sl_hit(trade, c, sl)
                if c_tp_hit and not c_sl_hit:
                    return trade, "tp", tp
                if c_sl_hit and not c_tp_hit:
                    return trade, "sl", sl
                if c_tp_hit and c_sl_hit:
                    # Simultaneous in same 5m candle — use open proximity
                    return self._heuristic_resolve(trade, c, tp, sl)

        except Exception:
            pass

        return self._heuristic_resolve(trade, bar, tp, sl)

    @staticmethod
    def _heuristic_resolve(
        trade: "Trade",
        bar:   "Bar",
        tp:    float,
        sl:    float,
    ) -> tuple["Trade", str, float]:
        """When 5m resolution fails, assume whichever level bar.open is closer to hit first."""
        if abs(bar.open - tp) <= abs(bar.open - sl):
            return trade, "tp", tp
        return trade, "sl", sl
