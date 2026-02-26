"""Strategy re-exports for engine_v2.

Primary entry points:
    AmplitudeStrategy  — unified strategy class (all coins, all models)
    load_levels()      — load amplitude level parameters from JSON

Data types:
    Candle, AmplitudeLevel, AmplitudeTrade  — from models.py

Legacy (backward compat):
    BTCAmplitudeStrategy, ETHAmplitudeStrategy, SOLAmplitudeStrategy  — aliases for AmplitudeStrategy
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

# ---------------------------------------------------------------------------
# Unified strategy + JSON loader
# ---------------------------------------------------------------------------
from ._amplitude_strategy import (
    AmplitudeStrategy,
    load_levels,
)

# ---------------------------------------------------------------------------
# Data types (canonical source: models.py)
# ---------------------------------------------------------------------------
from .models import Candle, AmplitudeLevel, AmplitudeTrade

# ---------------------------------------------------------------------------
# Legacy aliases — all redirect to unified AmplitudeStrategy + JSON levels
# ---------------------------------------------------------------------------
BTCAmplitudeStrategy = AmplitudeStrategy
ETHAmplitudeStrategy = AmplitudeStrategy
SOLAmplitudeStrategy = AmplitudeStrategy
DEFAULT_AMPLITUDE_LEVELS = load_levels("btc")
ETH_AMPLITUDE_LEVELS = load_levels("eth")
SOL_AMPLITUDE_LEVELS = load_levels("sol")

# ---------------------------------------------------------------------------
# AmplitudeEngineConfig
# ---------------------------------------------------------------------------

@dataclass
class AmplitudeEngineConfig:
    """Unified configuration for the Amplitude backtest engine."""

    initial_capital: float = 10_000.0
    cooling_period_hours: int = 10
    consolidation_hours: int = 4
    cycle_days: int = 15

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    consolidation_threshold: float = 1.3
    weekly_lookback_days: int = 7

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def derive_exit_reason(result: str | None) -> str:
    """Map trade result to human-readable exit_reason for CSV export."""
    if result == "success":
        return "止盈: success"
    elif result == "failed":
        return "止损: failed"
    elif result == "timeout":
        return "超时平仓: timeout"
    elif result == "cancelled":
        return "已取消"
    return result or ""


__all__ = [
    # unified
    "AmplitudeStrategy",
    "load_levels",
    # data types
    "Candle",
    "AmplitudeTrade",
    "AmplitudeLevel",
    # legacy compat
    "BTCAmplitudeStrategy",
    "DEFAULT_AMPLITUDE_LEVELS",
    "ETHAmplitudeStrategy",
    "ETH_AMPLITUDE_LEVELS",
    "SOLAmplitudeStrategy",
    "SOL_AMPLITUDE_LEVELS",
    # config
    "AmplitudeEngineConfig",
    # helpers
    "derive_exit_reason",
]
