"""Unified Amplitude Strategy — single class for all coins and models.

Replaces the three separate strategy files (_btc_amplitude, _eth_amplitude,
_sol_amplitude) with one parameterised class.

Model selection:
    "daily"  — uses 25×1h candles to detect real-time 24h swing completion
               (previously called "btc" model)
    "weekly" — uses N-day daily-candle high/low to determine amplitude level
               (ETH / SOL / any weekly-model coin)

Amplitude levels are loaded from coins.json (or passed directly).

Usage:
    from .strategies import AmplitudeStrategy, load_levels

    levels = load_levels("SOLUSDT")   # reads coins.json
    strategy = AmplitudeStrategy(model="weekly", levels=levels,
                                 consolidation_threshold=1.8,
                                 weekly_lookback_days=7)
"""

from __future__ import annotations

import json
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


# ---------------------------------------------------------------------------
# Re-export shared data types from the btc local copy so callers only need
# to import from this module.
# ---------------------------------------------------------------------------
from .models import Candle, AmplitudeLevel, AmplitudeTrade  # noqa: F401


# ---------------------------------------------------------------------------
# JSON level loader
# ---------------------------------------------------------------------------

_COINS_JSON = Path(__file__).parent / "coins.json"


def _parse_levels(raw: list[dict]) -> list[AmplitudeLevel]:
    """Convert raw JSON dicts to AmplitudeLevel objects."""
    levels: list[AmplitudeLevel] = []
    for r in raw:
        levels.append(AmplitudeLevel(
            key=r["key"],
            name=r["name"],
            amplitude=float(r["amplitude"]),
            confirm=float(r["confirm"]),
            take_profit_pct=float(r["take_profit_pct"]),
            leverage=float(r["leverage"]),
            stop_loss_pct=float(r["stop_loss_pct"]),
            invest_ratio=float(r["invest_ratio"]),
            daily_amp_threshold=r.get("daily_amp_threshold"),
            hourly_amp_threshold=r.get("hourly_amp_threshold"),
            hourly_count_threshold=r.get("hourly_count_threshold"),
        ))
    return levels


def load_levels(key: str) -> list[AmplitudeLevel]:
    """Load amplitude levels from coins.json.

    *key* can be:
      - A symbol (e.g. 'ETHUSDT') → reads inline ``levels`` array
      - A template name (e.g. 'eth', 'sol', 'btc') → reads from ``_templates``

    Raises KeyError if nothing matches.
    """
    with open(_COINS_JSON, encoding="utf-8") as f:
        data = json.load(f)

    # Try as symbol first (inline levels)
    sym = key.upper()
    if sym in data and isinstance(data[sym], dict) and "levels" in data[sym]:
        return _parse_levels(data[sym]["levels"])

    # Try as template name
    templates = data.get("_templates", {})
    if key in templates:
        return _parse_levels(templates[key])

    raise KeyError(f"No levels found for {key!r} in coins.json")


# ---------------------------------------------------------------------------
# Unified strategy class
# ---------------------------------------------------------------------------

class AmplitudeStrategy:
    """Unified amplitude strategy — works for any coin and either model.

    Args:
        model:                    "daily" or "weekly"
        levels:                   List of AmplitudeLevel (use load_levels())
        cooling_period_hours:     Hours to wait after a swing before consolidation
        consolidation_hours:      Window size for consolidation check (default 4)
        consolidation_threshold:  Max window amplitude (%) for consolidation
        cycle_days:               Timeout days before resetting state
        weekly_lookback_days:     Days to look back for weekly model (ignored for daily)
    """

    MODEL_DAILY  = "daily"
    MODEL_WEEKLY = "weekly"
    MODEL_HOURLY = "hourly"   # solr1 replication: 72h rolling 1h candle window
    MODEL_DSX    = "dsx"      # 5m resolution state machine (三币同仓)

    def __init__(
        self,
        model: str = MODEL_DAILY,
        levels: Optional[list[AmplitudeLevel]] = None,
        cooling_period_hours: int = 10,
        consolidation_hours: int = 4,
        consolidation_threshold: float = 1.3,
        cycle_days: int = 15,
        weekly_lookback_days: int = 7,
        hourly_lookback: int = 72,   # solr1 default: 72h window for level detection
    ):
        if model not in (self.MODEL_DAILY, self.MODEL_WEEKLY, self.MODEL_HOURLY, self.MODEL_DSX):
            raise ValueError(f"model must be 'daily', 'weekly', 'hourly' or 'dsx', got {model!r}")

        self.model = model
        # Sort descending so the largest level is matched first
        self.levels: list[AmplitudeLevel] = sorted(
            levels or load_levels("eth"),
            key=lambda x: x.amplitude,
            reverse=True,
        )
        self.level_map: dict[str, AmplitudeLevel] = {lv.key: lv for lv in self.levels}

        self.cooling_period_hours = cooling_period_hours
        self.consolidation_hours = consolidation_hours
        self.consolidation_threshold = consolidation_threshold
        self.cycle_days = cycle_days
        self.weekly_lookback_days = weekly_lookback_days
        self.hourly_lookback = hourly_lookback


    # ------------------------------------------------------------------
    # "daily" model — real-time 24h swing detection (former BTC model)
    # ------------------------------------------------------------------

    def detect_swing_completion(
        self,
        window: list[Candle],       # Last 25 × 1h candles
        daily_amp: Optional[float], # Current-day daily candle amplitude (%)
    ) -> Optional[tuple[str, str, float]]:
        """Check if a swing has completed in the 24h window.

        Returns (level_key, direction, swing_pct) or None.
        direction: 'up' | 'down'
        Only used by the 'daily' model.
        """
        if len(window) < 25:
            return None

        current_price = window[-1].close
        max_price = max(c.high for c in window)
        min_price = min(c.low for c in window)

        up_swing     = (max_price - min_price) / min_price * 100
        down_from_hi = (max_price - current_price) / max_price * 100
        up_from_lo   = (current_price - min_price) / min_price * 100

        for lv in self.levels:   # largest first
            matched = False

            if up_swing >= lv.amplitude:
                matched = True

            if lv.daily_amp_threshold and daily_amp is not None:
                if daily_amp >= lv.daily_amp_threshold:
                    matched = True

            if lv.hourly_amp_threshold:
                if any(c.amplitude >= lv.hourly_amp_threshold for c in window):
                    matched = True

            if lv.hourly_count_threshold:
                cnt = lv.hourly_count_threshold["count"]
                amp = lv.hourly_count_threshold["amp"]
                if sum(1 for c in window if c.amplitude >= amp) >= cnt:
                    matched = True

            if matched:
                if down_from_hi < 2.0:
                    return lv.key, "up", up_swing
                elif up_from_lo < 2.0:
                    return lv.key, "down", up_swing

        return None

    # ------------------------------------------------------------------
    # "weekly" model — N-day high/low level determination (ETH/SOL model)
    # ------------------------------------------------------------------

    def determine_weekly_level(
        self,
        weekly_high: float,
        weekly_low: float,
    ) -> str:
        """Determine amplitude level from previous N-day high/low.

        Returns a level key. Falls back to 'micro' if below all thresholds.
        Only used by the 'weekly' model.
        """
        if weekly_low <= 0:
            return "micro"
        weekly_amp = (weekly_high - weekly_low) / weekly_low * 100
        for lv in self.levels:   # largest first
            if weekly_amp >= lv.amplitude:
                return lv.key
        return "micro"

    def detect_swing_hourly(
        self,
        window: list[Candle],          # Last hourly_lookback+1 × 1h candles
        daily_amp: Optional[float] = None,  # Current-day daily candle amplitude (%)
    ) -> Optional[tuple[str, str, float]]:
        """Detect swing completion using a rolling hourly window — replicates solr1.

        Uses self.hourly_lookback (default 72) candles instead of 25.
        All 4 matching conditions are supported (same as solr1):
          1. Window amplitude >= level.amplitude
          2. Daily candle amplitude >= level.daily_amp_threshold  (if set)
          3. Any 1h candle amplitude >= level.hourly_amp_threshold (if set)
          4. Count of high-amplitude 1h candles >= hourly_count_threshold (if set)

        Returns (level_key, direction, swing_pct) or None.
        """
        if len(window) < self.hourly_lookback:
            return None

        current_price = window[-1].close
        max_price = max(c.high for c in window)
        min_price = min(c.low  for c in window)

        up_swing     = (max_price - min_price) / min_price * 100
        down_from_hi = (max_price - current_price) / max_price * 100
        up_from_lo   = (current_price - min_price) / min_price * 100

        for lv in self.levels:     # largest first (huge → ... → micro)
            matched = False

            # Condition 1: window amplitude threshold
            if up_swing >= lv.amplitude:
                matched = True

            # Condition 2: daily candle amplitude (optional)
            if lv.daily_amp_threshold and daily_amp is not None:
                if daily_amp >= lv.daily_amp_threshold:
                    matched = True

            # Condition 3: single 1h candle amplitude (optional)
            if lv.hourly_amp_threshold:
                if any(c.amplitude >= lv.hourly_amp_threshold for c in window):
                    matched = True

            # Condition 4: count of high-amplitude 1h candles (optional)
            if lv.hourly_count_threshold:
                cnt = lv.hourly_count_threshold["count"]
                amp = lv.hourly_count_threshold["amp"]
                if sum(1 for c in window if c.amplitude >= amp) >= cnt:
                    matched = True

        # solr1 original: check outside loop — uses last iterated level (smallest)
        if matched:
            if down_from_hi <= up_from_lo:
                return lv.key, "up", up_swing
            else:
                return lv.key, "down", up_swing

        return None



    # ------------------------------------------------------------------
    # Shared — consolidation + entry/exit helpers
    # ------------------------------------------------------------------

    def check_consolidation(self, recent: list[Candle]) -> bool:
        """Return True if the last N candles form a tight consolidation."""
        if len(recent) < self.consolidation_hours:
            return False
        window = recent[-self.consolidation_hours:]
        w_high = max(c.high for c in window)
        w_low  = min(c.low  for c in window)
        w_amp  = (w_high - w_low) / w_low * 100 if w_low > 0 else 999.0
        return w_amp < self.consolidation_threshold

    def breakout_pct(self, current_price: float, base_price: float) -> float:
        return (current_price - base_price) / base_price * 100

    def should_enter_long(self, change_pct: float, level_key: str) -> bool:
        return change_pct >= self.level_map[level_key].confirm

    def should_enter_short(self, change_pct: float, level_key: str) -> bool:
        return change_pct <= -self.level_map[level_key].confirm

    def calculate_tp_sl(
        self, entry_price: float, direction: str, level_key: str
    ) -> tuple[float, float]:
        lv = self.level_map[level_key]
        if direction == "long":
            return entry_price * (1 + lv.take_profit_pct / 100), entry_price * (1 - lv.stop_loss_pct / 100)
        return entry_price * (1 - lv.take_profit_pct / 100), entry_price * (1 + lv.stop_loss_pct / 100)

    def calculate_profit(self, invest_amount: float, result: str, level_key: str) -> float:
        lv = self.level_map[level_key]
        if result == "target":
            return invest_amount * (lv.take_profit_pct * lv.leverage / 100)
        return -invest_amount * (lv.stop_loss_pct * lv.leverage / 100)

    def invest_amount(self, capital: float, level_key: str) -> float:
        return capital * self.level_map[level_key].invest_ratio

    # ------------------------------------------------------------------
    # Shared — 5m / 1h TP/SL priority resolution
    # ------------------------------------------------------------------

    @staticmethod
    def resolve_5m_priority(
        candles_5m: list[Candle],
        tp_price: float,
        sl_price: float,
        direction: str,
    ) -> tuple[Optional[str], Optional[datetime]]:
        for c in candles_5m:
            hit_tp = (c.high >= tp_price) if direction == "long" else (c.low <= tp_price)
            hit_sl = (c.low  <= sl_price) if direction == "long" else (c.high >= sl_price)

            if hit_tp and not hit_sl:
                return "target", c.open_time
            if hit_sl and not hit_tp:
                return "stop_loss", c.open_time
            if hit_tp and hit_sl:
                if abs(c.open - tp_price) < abs(c.open - sl_price):
                    return "target", c.open_time
                return "stop_loss", c.open_time
        return None, None

    @staticmethod
    def resolve_1h_priority(
        candles_1h: list[Candle],
        tp_price: float,
        sl_price: float,
        direction: str,
    ) -> tuple[Optional[str], Optional[int], Optional[datetime]]:
        tp_idx: Optional[int] = None
        sl_idx: Optional[int] = None

        for i, c in enumerate(candles_1h):
            if direction == "long":
                if sl_idx is None and c.low  <= sl_price: sl_idx = i
                if tp_idx is None and c.high >= tp_price: tp_idx = i
            else:
                if sl_idx is None and c.high >= sl_price: sl_idx = i
                if tp_idx is None and c.low  <= tp_price: tp_idx = i
            if tp_idx is not None and sl_idx is not None:
                break

        if tp_idx is None and sl_idx is None:
            return None, None, None
        if tp_idx is None:
            return "stop_loss", sl_idx, candles_1h[sl_idx].open_time
        if sl_idx is None:
            return "target",    tp_idx, candles_1h[tp_idx].open_time
        if sl_idx < tp_idx:
            return "stop_loss", sl_idx, candles_1h[sl_idx].open_time
        if tp_idx < sl_idx:
            return "target",    tp_idx, candles_1h[tp_idx].open_time
        return "same_hour", tp_idx, candles_1h[tp_idx].open_time
