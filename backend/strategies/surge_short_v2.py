"""Surge Short V2 Strategy - 卖量暴涨做空策略 v2.

基于 hm1zkd4.py 的全功能集成版，相比 V1 新增：
- 5分钟K线精度入场/出场
- 2h / 12h 动态止盈重评估（基于5分钟K线）
- 12h 提前止损
- 观察模式（止损后虚拟跟踪）
- 虚拟仓位追踪
- 买卖量比值风控
- 连续买量倍数风控
- 建仓涨幅区间风控

保持 V1（surge_short.py）不变，便于对比验证。
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional

from backend.core.models import OHLCV, Signal, SignalType
from backend.strategies.base import BaseStrategy


class CoinStrength(str, Enum):
    """Coin strength classification for dynamic take-profit."""
    STRONG = "strong"
    MEDIUM = "medium"
    WEAK = "weak"


class PositionStatus(str, Enum):
    """Position lifecycle status."""
    NORMAL = "normal"
    OBSERVING = "observing"
    VIRTUAL_TRACKING = "virtual_tracking"


@dataclass
class SurgeSignalV2:
    """A surge signal from the scanner."""
    symbol: str
    timestamp: datetime
    price: Decimal
    surge_ratio: float
    hourly_sell_volume: Decimal
    daily_avg_sell_volume: Decimal
    signal_account_ratio: Optional[float] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class SurgePositionV2:
    """Extended position info for surge short v2 strategy."""
    symbol: str
    side: str  # "short"
    entry_price: Decimal
    entry_time: datetime
    size: Decimal
    margin: Decimal
    signal: SurgeSignalV2

    # Dynamic take-profit tracking
    strength: CoinStrength = CoinStrength.STRONG
    tp_pct: Decimal = Decimal("0.33")
    strength_evaluated_2h: bool = False
    strength_evaluated_12h: bool = False

    # Early stop tracking
    checked_2h_early_stop: bool = False
    checked_12h_early_stop: bool = False
    early_stop_triggered: bool = False
    early_stop_reason: str = ""

    # Price tracking
    max_price_since_entry: Decimal = Decimal("0")
    min_price_since_entry: Decimal = Decimal("999999999")

    # Position status
    status: PositionStatus = PositionStatus.NORMAL

    # Observing mode fields
    observing_since: Optional[datetime] = None
    observing_entry_price: Optional[Decimal] = None
    weak_24h_pnl: Optional[Decimal] = None
    capital_already_returned: bool = False

    # Virtual tracking fields
    is_virtual_tracking: bool = False
    virtual_entry_price: Optional[Decimal] = None
    virtual_entry_date: Optional[str] = None

    # Risk data (recorded at entry for analysis)
    entry_account_ratio: Optional[float] = None
    intraday_buy_ratio: float = 0.0
    intraday_sell_ratio: float = 0.0
    buy_acceleration: float = 0.0
    premium_24h_change: Optional[float] = None
    entry_premium: Optional[float] = None
    signal_open_interest: float = 0.0
    entry_open_interest: float = 0.0

    # For detailed reporting
    max_up_2h: Optional[float] = None
    max_up_24h: Optional[float] = None
    dynamic_tp_2h_pct_drop: Optional[float] = None
    dynamic_tp_2h_result: Optional[str] = None
    tp_pct_used: Optional[float] = None


class SurgeShortV2Strategy(BaseStrategy):
    """Surge Short V2 Strategy - 卖量暴涨做空策略 v2.

    Differences from V1:
    - Uses 5-minute candles for precise entry/exit timing
    - Dynamic TP re-evaluation at 2h/12h using 5m data
    - 12h early stop mechanism
    - Observing mode after weak 24h performance
    - Virtual position tracking after observing stop-loss
    - More risk filters (buy/sell ratio, consecutive buy, entry gain range)

    Parameters:
        stop_loss_pct: 止损百分比 (default: 0.18 = 18%)
        strong_tp_pct: 强势币止盈 (default: 0.33 = 33%)
        medium_tp_pct: 中等币止盈 (default: 0.21 = 21%)
        weak_tp_pct: 弱势币止盈 (default: 0.10 = 10%)
        max_hold_hours: 最大持仓时间 (default: 72)
        enable_12h_early_stop: 是否启用12h提前止损
        early_stop_12h_threshold: 12h涨幅止损阈值 (default: 0.037)
        enable_weak_24h_exit: 是否启用24h弱势观察模式
        weak_24h_threshold: 24h弱势判定阈值 (default: 0.08)
    """

    def __init__(
        self,
        stop_loss_pct: Decimal = Decimal("0.18"),
        strong_tp_pct: Decimal = Decimal("0.33"),
        medium_tp_pct: Decimal = Decimal("0.21"),
        weak_tp_pct: Decimal = Decimal("0.10"),
        max_hold_hours: int = 72,
        # 2h evaluation
        strength_eval_2h_ratio: float = 0.60,
        strength_eval_2h_growth_threshold: float = 0.055,
        # 12h evaluation
        strength_eval_12h_ratio: float = 0.60,
        strength_eval_12h_growth_threshold: float = 0.075,
        # Early stop
        enable_2h_early_stop: bool = False,
        early_stop_2h_threshold: float = 0.036,
        enable_12h_early_stop: bool = True,
        early_stop_12h_threshold: float = 0.037,
        # 24h observing
        enable_weak_24h_exit: bool = False,
        weak_24h_threshold: float = 0.08,
        # 24h max gain exit
        enable_max_gain_24h_exit: bool = False,
        max_gain_24h_threshold: float = 0.063,
        **kwargs,
    ):
        super().__init__(**kwargs)

        # Stop loss
        self.stop_loss_pct = stop_loss_pct

        # Take profit tiers
        self.strong_tp_pct = strong_tp_pct
        self.medium_tp_pct = medium_tp_pct
        self.weak_tp_pct = weak_tp_pct

        # Time limits
        self.max_hold_hours = max_hold_hours

        # 2h strength evaluation
        self.strength_eval_2h_ratio = strength_eval_2h_ratio
        self.strength_eval_2h_growth_threshold = strength_eval_2h_growth_threshold

        # 12h strength evaluation
        self.strength_eval_12h_ratio = strength_eval_12h_ratio
        self.strength_eval_12h_growth_threshold = strength_eval_12h_growth_threshold

        # Early stop
        self.enable_2h_early_stop = enable_2h_early_stop
        self.early_stop_2h_threshold = Decimal(str(early_stop_2h_threshold))
        self.enable_12h_early_stop = enable_12h_early_stop
        self.early_stop_12h_threshold = Decimal(str(early_stop_12h_threshold))

        # Observing mode
        self.enable_weak_24h_exit = enable_weak_24h_exit
        self.weak_24h_threshold = Decimal(str(weak_24h_threshold))

        # 24h max gain exit
        self.enable_max_gain_24h_exit = enable_max_gain_24h_exit
        self.max_gain_24h_threshold = Decimal(str(max_gain_24h_threshold))

    @property
    def name(self) -> str:
        return (
            f"Surge Short V2 "
            f"(SL:{self.stop_loss_pct:.0%}, "
            f"TP:{self.strong_tp_pct:.0%}/{self.medium_tp_pct:.0%}/{self.weak_tp_pct:.0%})"
        )

    @property
    def description(self) -> str:
        return (
            f"卖量暴涨做空策略 V2 - "
            f"止损{self.stop_loss_pct:.0%}, "
            f"动态止盈(强{self.strong_tp_pct:.0%}/中{self.medium_tp_pct:.0%}/弱{self.weak_tp_pct:.0%}), "
            f"最大持仓{self.max_hold_hours}小时, "
            f"12h提前止损{'ON' if self.enable_12h_early_stop else 'OFF'}"
        )

    def on_candle(self, candle: OHLCV) -> Optional[Signal]:
        """Process candle — entry logic handled by SignalEngineV2."""
        self.add_candle(candle)
        return None

    def reset(self) -> None:
        """Reset strategy state."""
        super().reset()
