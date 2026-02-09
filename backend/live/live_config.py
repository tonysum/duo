"""Live trading configuration.

Mirrors SurgeShortEngineConfig V2 parameters for consistency between
backtest and live trading. Adds real-time-specific settings (scan interval,
monitor interval, persistence path).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from backend.backtest.risk_filters import RiskFilterConfig


@dataclass
class LiveTradingConfig:
    """Unified configuration for paper / live trading."""

    # ── Capital & Leverage ──────────────────────────────────────────────
    initial_capital: Decimal = Decimal("10000")
    leverage: int = 4
    position_size_pct: Decimal = Decimal("0.05")
    max_positions: int = 10
    max_entries_per_day: int = 20
    max_position_value_ratio: float = 0.5
    min_capital_ratio: float = 0.1
    commission_rate: Decimal = Decimal("0.0004")

    # ── V2 Strategy Parameters ──────────────────────────────────────────
    stop_loss_pct: float = 18.0
    strong_tp_pct: float = 33.0
    medium_tp_pct: float = 21.0
    weak_tp_pct: float = 10.0
    max_hold_hours: int = 72

    # V2 early-stop
    enable_2h_early_stop: bool = True
    early_stop_2h_threshold: float = 0.02
    enable_12h_early_stop: bool = True
    early_stop_12h_threshold: float = 0.03

    # V2 weak-24h exit → Observing
    enable_weak_24h_exit: bool = True
    weak_24h_threshold: float = -0.01

    # V2 max-gain 24h exit
    enable_max_gain_24h_exit: bool = True
    max_gain_24h_threshold: float = 0.05

    # V2 strength evaluation
    strength_eval_2h_growth: float = 0.055
    strength_eval_2h_ratio: float = 0.60
    strength_eval_12h_growth: float = 0.075
    strength_eval_12h_ratio: float = 0.60

    # ── Risk Filters ───────────────────────────────────────────────────
    enable_risk_filters: bool = True
    risk_filter_config: Optional[RiskFilterConfig] = None

    # ── Signal Scanning ────────────────────────────────────────────────
    surge_threshold: float = 10.0
    surge_max_multiple: float = 14008.0
    scan_interval_seconds: int = 3600  # 1 hour

    # ── Position Monitoring ────────────────────────────────────────────
    monitor_interval_seconds: int = 30

    # ── Persistence ────────────────────────────────────────────────────
    paper_db_path: str = "data/paper_trades.db"
