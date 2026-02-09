"""Backtest configuration."""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from backend.core.models import Timeframe


class BacktestConfig(BaseModel):
    """Configuration for a backtest run."""
    
    # Data settings
    symbol: str = Field(..., description="Trading pair symbol")
    timeframe: Timeframe = Field(default=Timeframe.H1, description="Candle timeframe")
    start_date: Optional[datetime] = Field(default=None, description="Backtest start date")
    end_date: Optional[datetime] = Field(default=None, description="Backtest end date")
    
    # Capital settings
    initial_capital: Decimal = Field(
        default=Decimal("10000"), 
        gt=0, 
        description="Starting capital in quote currency"
    )
    
    # Position settings
    leverage: int = Field(default=1, ge=1, le=125, description="Leverage multiplier")
    position_size_pct: Decimal = Field(
        default=Decimal("0.05"), 
        gt=0, 
        le=1, 
        description="Percentage of capital to use per trade (e.g., 0.05 = 5%)"
    )
    max_positions: int = Field(
        default=1,
        ge=1,
        description="Maximum concurrent positions allowed"
    )
    max_entries_per_day: Optional[int] = Field(
        default=None,
        ge=1,
        description="Maximum new entries per day (None = unlimited)"
    )
    
    # Cost settings
    commission_rate: Decimal = Field(
        default=Decimal("0.0004"),  # 4 bps = 0.04%
        ge=0,
        description="Commission rate per trade"
    )
    slippage_rate: Decimal = Field(
        default=Decimal("0.0001"),  # 1 bp slippage
        ge=0,
        description="Estimated slippage per trade"
    )
    
    # Risk settings
    stop_loss_pct: Optional[Decimal] = Field(
        default=None, 
        description="Stop loss percentage (e.g., 0.02 = 2%)"
    )
    take_profit_pct: Optional[Decimal] = Field(
        default=None, 
        description="Take profit percentage (e.g., 0.05 = 5%)"
    )
    max_drawdown_pct: Optional[Decimal] = Field(
        default=None,
        description="Maximum drawdown before stopping (e.g., 0.20 = 20%)"
    )
    max_hold_hours: Optional[int] = Field(
        default=None,
        ge=1,
        description="Maximum hours to hold a position (e.g., 72 = 3 days)"
    )
    
    # Execution settings
    use_close_price: bool = Field(
        default=True, 
        description="Execute at close price (vs next open)"
    )
    entry_window_minutes: int = Field(
        default=60,
        ge=1,
        description="Minutes to wait for entry after signal (for signal-driven strategies)"
    )

    model_config = {"frozen": True}
