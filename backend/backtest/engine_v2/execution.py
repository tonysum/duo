"""Execution — order matching simulation for engine_v2.

Simulates:
  1. Entry confirmation: find the first 5m candle that touches entry_price.
  2. TP/SL resolution: scan future 1h candles, drill into 5m on same-hour conflicts.

All priority logic delegates to BTCAmplitudeStrategy.resolve_5m_priority()
and resolve_1h_priority() — no duplication.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional, TYPE_CHECKING

from .strategies import Candle

if TYPE_CHECKING:
    from .data_feed import DataFeed


class Execution:
    """Simulates exchange order matching.

    Args:
        feed:    DataFeed instance for loading 5m candles.
        strategy: BTCAmplitudeStrategy (or ETHAmplitudeStrategy) instance,
                  used for resolve_5m_priority / resolve_1h_priority.
        symbol:  Trading symbol, e.g. "BTCUSDT".
    """

    def __init__(self, feed: "DataFeed", strategy, symbol: str) -> None:
        self._feed = feed
        self._strategy = strategy
        self._symbol = symbol

    # ------------------------------------------------------------------
    # Entry confirmation
    # ------------------------------------------------------------------

    def find_entry(
        self,
        entry_hour: "datetime",  # noqa: F821
        entry_price: float,
        direction: str,
    ) -> Optional[Candle]:
        """Find the first 5m candle within *entry_hour* that touches *entry_price*.

        Returns:
            The matching 5m Candle, or None if no candle touches the price.
        """
        hour_end = entry_hour + timedelta(hours=1)
        candles_5m = self._feed.load_5m(self._symbol, entry_hour, hour_end)
        for c in candles_5m:
            if direction == "long" and c.high >= entry_price:
                return c
            if direction == "short" and c.low <= entry_price:
                return c
        return None

    # ------------------------------------------------------------------
    # TP / SL resolution
    # ------------------------------------------------------------------

    def resolve_exit(
        self,
        candles_1h: list[Candle],
        entry_idx: int,
        tp_price: float,
        sl_price: float,
        direction: str,
        max_holding_hours: int = 0,
        filled_time: Optional["datetime"] = None,  # noqa: F821
    ) -> tuple[Optional[str], Optional["datetime"], int, Optional[float]]:  # noqa: F821
        """Scan future 1h candles for TP/SL trigger with optional timeout.

        When the same 1h candle touches both TP and SL, drills into 5m candles
        to determine which triggered first.

        If ``max_holding_hours`` > 0 and neither TP nor SL is hit within that
        window, the trade is force-closed at market price (``"timeout"``).

        Args:
            candles_1h:         Full list of 1h candles (from DataFeed.load_1h).
            entry_idx:          Index of the entry candle in candles_1h.
            tp_price:           Take-profit price.
            sl_price:           Stop-loss price.
            direction:          "long" or "short".
            max_holding_hours:  Max hours before force-close (0 = no limit).
            filled_time:        Actual 5m entry time (for accurate holding calc).
                                Falls back to candles_1h[entry_idx].open_time if None.

        Returns:
            (result, exit_time, holding_hours, timeout_exit_price)
            result: "target" | "stop_loss" | "timeout" | None (still pending)
            timeout_exit_price: close price at timeout candle (only set for timeout)
        """
        future = candles_1h[entry_idx:]
        # Reference time for holding calculation: prefer filled_time (5m precision)
        ref_time = filled_time or (candles_1h[entry_idx].open_time if future else None)

        # Truncate scan window when timeout is active — avoids scanning
        # thousands of candles for trades that will timeout anyway.
        if max_holding_hours > 0 and len(future) > max_holding_hours + 2:
            scan_window = future[:max_holding_hours + 2]  # +2 for boundary safety
        else:
            scan_window = future
        result_1h, hit_idx, hit_time = self._strategy.resolve_1h_priority(
            scan_window, tp_price, sl_price, direction
        )

        # Always drill into 5m for precise exit time (not just same_hour)
        if result_1h in ("target", "stop_loss", "same_hour") and hit_idx is not None:
            hour_start = future[hit_idx].open_time
            hour_end = hour_start + timedelta(hours=1)
            candles_5m = self._feed.load_5m(self._symbol, hour_start, hour_end)

            # When the hit is on the entry hour, skip 5m candles at or before
            # the fill time to avoid look-ahead bias on the entry bar.
            if filled_time is not None and hit_idx == 0:
                candles_5m = [c for c in candles_5m if c.open_time > filled_time]

            if result_1h == "same_hour":
                result_5m, exit_time_5m = self._strategy.resolve_5m_priority(
                    candles_5m, tp_price, sl_price, direction
                )
                if result_5m:
                    result_1h = result_5m
                    hit_time = exit_time_5m or hour_start
                else:
                    result_1h = "stop_loss"
                    hit_time = hour_start
            else:
                # Single hit (target or stop_loss) — find exact 5m candle
                found_5m = False
                for c5 in candles_5m:
                    if result_1h == "target":
                        if direction == "long" and c5.high >= tp_price:
                            hit_time = c5.open_time
                            found_5m = True
                            break
                        if direction == "short" and c5.low <= tp_price:
                            hit_time = c5.open_time
                            found_5m = True
                            break
                    else:  # stop_loss
                        if direction == "long" and c5.low <= sl_price:
                            hit_time = c5.open_time
                            found_5m = True
                            break
                        if direction == "short" and c5.high >= sl_price:
                            hit_time = c5.open_time
                            found_5m = True
                            break
                # If no 5m candle matched after filtering (entry-hour edge case),
                # the hit must be on a later hour — re-scan without entry hour.
                if not found_5m and hit_idx == 0 and len(future) > 1:
                    later = future[1:]
                    r2, idx2, t2 = self._strategy.resolve_1h_priority(
                        later, tp_price, sl_price, direction
                    )
                    if r2 in ("target", "stop_loss") and idx2 is not None:
                        result_1h = r2
                        h2_start = later[idx2].open_time
                        h2_end = h2_start + timedelta(hours=1)
                        c5_later = self._feed.load_5m(self._symbol, h2_start, h2_end)
                        hit_time = h2_start  # fallback
                        for c5 in c5_later:
                            if r2 == "target":
                                if direction == "long" and c5.high >= tp_price:
                                    hit_time = c5.open_time
                                    break
                                if direction == "short" and c5.low <= tp_price:
                                    hit_time = c5.open_time
                                    break
                            else:
                                if direction == "long" and c5.low <= sl_price:
                                    hit_time = c5.open_time
                                    break
                                if direction == "short" and c5.high >= sl_price:
                                    hit_time = c5.open_time
                                    break
                    elif r2 == "same_hour" and idx2 is not None:
                        h2_start = later[idx2].open_time
                        h2_end = h2_start + timedelta(hours=1)
                        c5_later = self._feed.load_5m(self._symbol, h2_start, h2_end)
                        r5, t5 = self._strategy.resolve_5m_priority(
                            c5_later, tp_price, sl_price, direction
                        )
                        result_1h = r5 or "stop_loss"
                        hit_time = t5 or h2_start

        if result_1h in ("target", "stop_loss"):
            holding = (
                int((hit_time - ref_time).total_seconds() / 3600)
                if hit_time and ref_time else 0
            )
            # Check if TP/SL hit is beyond timeout window
            if max_holding_hours > 0 and holding > max_holding_hours:
                timeout_idx = min(max_holding_hours, len(future) - 1)
                timeout_candle = future[timeout_idx]
                return "timeout", timeout_candle.open_time, max_holding_hours, timeout_candle.close
            return result_1h, hit_time, holding, None

        # Pending (no TP/SL hit in data) — also force timeout if within data range
        if max_holding_hours > 0 and len(future) > max_holding_hours:
            timeout_candle = future[max_holding_hours]
            return "timeout", timeout_candle.open_time, max_holding_hours, timeout_candle.close

        return None, None, 0, None

