"""Core data models for engine_v2.

Defines the three fundamental dataclasses used throughout the engine:
    Candle          — OHLCV candle bar
    AmplitudeLevel  — Parameters for one amplitude tier
    AmplitudeTrade  — Trade signal + result record
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


# ---------------------------------------------------------------------------
# Candle
# ---------------------------------------------------------------------------

@dataclass
class Candle:
    """A single OHLCV candle."""
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def amplitude(self) -> float:
        """(high - low) / low * 100"""
        return (self.high - self.low) / self.low * 100 if self.low > 0 else 0.0

    @property
    def hour_pct(self) -> float:
        """(close - open) / open * 100"""
        return (self.close - self.open) / self.open * 100 if self.open > 0 else 0.0


# ---------------------------------------------------------------------------
# Amplitude level definition
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeLevel:
    """Parameters for one amplitude tier."""
    key: str
    name: str
    amplitude: float           # Window swing threshold (%)
    confirm: float             # Breakout confirmation threshold (%)
    take_profit_pct: float     # Take-profit (%) from entry price
    leverage: float            # Leverage multiplier
    stop_loss_pct: float       # Stop-loss (%) from entry price
    invest_ratio: float        # Fraction of capital to invest

    # Optional extra conditions
    daily_amp_threshold: Optional[float] = None
    hourly_amp_threshold: Optional[float] = None
    hourly_count_threshold: Optional[dict] = None   # {'count': N, 'amp': X}


# ---------------------------------------------------------------------------
# Trade record
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeTrade:
    """A single trade signal + result."""
    entry_time: datetime
    entry_price: float
    base_price: float
    direction: str             # 'long' | 'short'
    level: str                 # amplitude level key
    target_pct: float
    target_price: float
    leverage: float
    status: str = "pending"    # pending | filled | cancelled
    result: str = "pending"    # pending | success | failed | cancelled

    # Filled after analysis
    filled_time: Optional[datetime] = None
    exit_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    holding_hours: Optional[int] = None
    actual_pct: float = 0.0
    profit_pct: float = 0.0
    profit_amount: float = 0.0
    capital_after: float = 0.0
    capital_before: float = 0.0
    stop_loss_pct: float = 0.0
    stop_loss_price: float = 0.0
    invest_amount: float = 0.0
    position_size: float = 0.0
    cancel_reason: str = ""     # e.g. "5m未触及入场价" | "已有持仓" | ""
