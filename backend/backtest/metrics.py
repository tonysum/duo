"""Backtest performance metrics calculation."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional
import math

from backend.core.models import Trade, Portfolio
from backend.core.time_utils import format_date


@dataclass
class BacktestMetrics:
    """Comprehensive backtest performance metrics."""
    
    # Basic info
    symbol: str
    timeframe: str
    start_date: datetime
    end_date: datetime
    duration_days: int
    
    # Capital metrics
    initial_capital: Decimal
    final_capital: Decimal
    total_return: Decimal  # Percentage
    total_return_abs: Decimal  # Absolute value
    
    # Trade metrics
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float  # Percentage
    
    # PnL metrics
    gross_profit: Decimal
    gross_loss: Decimal
    net_profit: Decimal
    profit_factor: float  # gross_profit / gross_loss
    
    # Average metrics
    avg_trade_pnl: Decimal
    avg_winning_trade: Decimal
    avg_losing_trade: Decimal
    avg_trade_duration: timedelta
    
    # Best/Worst
    best_trade: Decimal
    worst_trade: Decimal
    
    # Risk metrics
    max_drawdown: Decimal  # Percentage
    max_drawdown_abs: Decimal  # Absolute value
    max_drawdown_duration: timedelta
    
    # Risk-adjusted metrics
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    
    # Other
    total_commission: Decimal
    exposure_time: float  # Percentage of time in market
    
    # Equity curve data (for plotting)
    equity_curve: list[tuple[datetime, Decimal]]

    def summary(self) -> str:
        """Generate a text summary of the metrics."""
        return f"""
╔══════════════════════════════════════════════════════════════╗
║                    BACKTEST RESULTS                          ║
╠══════════════════════════════════════════════════════════════╣
║  Symbol: {self.symbol:<15}  Timeframe: {self.timeframe:<10}       ║
║  Period: {format_date(self.start_date)} → {format_date(self.end_date)} UTC ({self.duration_days} days)  ║
╠══════════════════════════════════════════════════════════════╣
║  RETURNS                                                     ║
║  ────────────────────────────────────────────────────────    ║
║  Initial Capital:    ${self.initial_capital:>12,.2f}                    ║
║  Final Capital:      ${self.final_capital:>12,.2f}                    ║
║  Total Return:       {self.total_return:>+12.2f}%                    ║
║  Net Profit:         ${self.net_profit:>+12,.2f}                    ║
╠══════════════════════════════════════════════════════════════╣
║  TRADES                                                      ║
║  ────────────────────────────────────────────────────────    ║
║  Total Trades:       {self.total_trades:>12}                          ║
║  Winning:            {self.winning_trades:>12}  ({self.win_rate:.1f}%)                 ║
║  Losing:             {self.losing_trades:>12}                          ║
║  Avg Trade PnL:      ${self.avg_trade_pnl:>+12,.2f}                    ║
║  Best Trade:         ${self.best_trade:>+12,.2f}                    ║
║  Worst Trade:        ${self.worst_trade:>+12,.2f}                    ║
╠══════════════════════════════════════════════════════════════╣
║  RISK METRICS                                                ║
║  ────────────────────────────────────────────────────────    ║
║  Max Drawdown:       {self.max_drawdown:>+12.2f}%                    ║
║  Sharpe Ratio:       {self.sharpe_ratio:>12.2f}                          ║
║  Sortino Ratio:      {self.sortino_ratio:>12.2f}                          ║
║  Profit Factor:      {self.profit_factor:>12.2f}                          ║
╠══════════════════════════════════════════════════════════════╣
║  COSTS                                                       ║
║  ────────────────────────────────────────────────────────    ║
║  Total Commission:   ${self.total_commission:>12,.2f}                    ║
║  Exposure Time:      {self.exposure_time:>12.1f}%                    ║
╚══════════════════════════════════════════════════════════════╝
"""


def calculate_metrics(
    portfolio: Portfolio,
    equity_curve: list[tuple[datetime, Decimal]],
    config_symbol: str,
    config_timeframe: str,
    start_date: datetime,
    end_date: datetime,
) -> BacktestMetrics:
    """Calculate comprehensive backtest metrics from portfolio and equity curve."""
    
    trades = portfolio.trades
    initial_capital = portfolio.initial_capital
    
    # Duration
    duration = end_date - start_date
    duration_days = max(duration.days, 1)
    
    # Final capital from equity curve
    final_capital = equity_curve[-1][1] if equity_curve else initial_capital
    
    # Returns
    total_return_abs = final_capital - initial_capital
    total_return = (total_return_abs / initial_capital) * 100
    
    # Trade counts
    total_trades = len(trades)
    winning_trades = sum(1 for t in trades if t.net_pnl > 0)
    losing_trades = total_trades - winning_trades
    win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0.0
    
    # PnL breakdown
    gross_profit = sum((t.net_pnl for t in trades if t.net_pnl > 0), Decimal(0))
    gross_loss = abs(sum((t.net_pnl for t in trades if t.net_pnl < 0), Decimal(0)))
    net_profit = gross_profit - gross_loss
    profit_factor = float(gross_profit / gross_loss) if gross_loss > 0 else float('inf')
    
    # Average metrics
    avg_trade_pnl = Decimal(net_profit / total_trades) if total_trades > 0 else Decimal(0)
    avg_winning = Decimal(gross_profit / winning_trades) if winning_trades > 0 else Decimal(0)
    avg_losing = Decimal(-gross_loss / losing_trades) if losing_trades > 0 else Decimal(0)
    
    # Trade duration
    total_duration = sum((t.exit_time - t.entry_time for t in trades), timedelta())
    avg_duration = total_duration / total_trades if total_trades > 0 else timedelta()
    
    # Best/worst trades
    trade_pnls = [t.net_pnl for t in trades]
    best_trade = max(trade_pnls) if trade_pnls else Decimal(0)
    worst_trade = min(trade_pnls) if trade_pnls else Decimal(0)
    
    # Drawdown calculation
    max_dd, max_dd_abs, max_dd_duration = _calculate_drawdown(equity_curve)
    
    # Risk-adjusted returns
    returns = _calculate_returns(equity_curve)
    sharpe = _calculate_sharpe(returns, duration_days)
    sortino = _calculate_sortino(returns, duration_days)
    calmar = float(total_return / abs(max_dd)) if max_dd != 0 else 0.0
    
    # Costs
    total_commission = sum((t.commission for t in trades), Decimal(0))
    
    # Exposure time
    exposure_time = _calculate_exposure(trades, start_date, end_date)
    
    return BacktestMetrics(
        symbol=config_symbol,
        timeframe=config_timeframe,
        start_date=start_date,
        end_date=end_date,
        duration_days=duration_days,
        initial_capital=initial_capital,
        final_capital=final_capital,
        total_return=total_return,
        total_return_abs=total_return_abs,
        total_trades=total_trades,
        winning_trades=winning_trades,
        losing_trades=losing_trades,
        win_rate=win_rate,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        net_profit=net_profit,
        profit_factor=profit_factor,
        avg_trade_pnl=avg_trade_pnl,
        avg_winning_trade=avg_winning,
        avg_losing_trade=avg_losing,
        avg_trade_duration=avg_duration,
        best_trade=best_trade,
        worst_trade=worst_trade,
        max_drawdown=max_dd,
        max_drawdown_abs=max_dd_abs,
        max_drawdown_duration=max_dd_duration,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        calmar_ratio=calmar,
        total_commission=total_commission,
        exposure_time=exposure_time,
        equity_curve=equity_curve,
    )


def _calculate_drawdown(
    equity_curve: list[tuple[datetime, Decimal]]
) -> tuple[Decimal, Decimal, timedelta]:
    """Calculate maximum drawdown metrics."""
    if not equity_curve:
        return Decimal(0), Decimal(0), timedelta()
    
    peak = equity_curve[0][1]
    max_dd_pct = Decimal(0)
    max_dd_abs = Decimal(0)
    
    # Track drawdown duration
    dd_start: Optional[datetime] = None
    max_dd_duration = timedelta()
    current_dd_start: Optional[datetime] = None
    
    for timestamp, equity in equity_curve:
        if equity > peak:
            peak = equity
            if current_dd_start:
                dd_duration = timestamp - current_dd_start
                if dd_duration > max_dd_duration:
                    max_dd_duration = dd_duration
                current_dd_start = None
        else:
            if current_dd_start is None:
                current_dd_start = timestamp
            
            dd = peak - equity
            dd_pct = (dd / peak) * 100
            
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct
                max_dd_abs = dd
    
    return max_dd_pct, max_dd_abs, max_dd_duration


def _calculate_returns(
    equity_curve: list[tuple[datetime, Decimal]]
) -> list[float]:
    """Calculate period returns from equity curve."""
    if len(equity_curve) < 2:
        return []
    
    returns = []
    for i in range(1, len(equity_curve)):
        prev = float(equity_curve[i-1][1])
        curr = float(equity_curve[i][1])
        if prev > 0:
            returns.append((curr - prev) / prev)
    
    return returns


def _calculate_sharpe(returns: list[float], duration_days: int) -> float:
    """Calculate annualized Sharpe ratio (assuming 0 risk-free rate)."""
    if not returns or len(returns) < 2:
        return 0.0
    
    mean_return = sum(returns) / len(returns)
    variance = sum((r - mean_return) ** 2 for r in returns) / len(returns)
    std = math.sqrt(variance) if variance > 0 else 0
    
    if std == 0:
        return 0.0
    
    # Annualize (assuming daily returns, ~252 trading days)
    periods_per_year = 252 * 24  # Hourly data
    annualized_return = mean_return * periods_per_year
    annualized_std = std * math.sqrt(periods_per_year)
    
    return annualized_return / annualized_std


def _calculate_sortino(returns: list[float], duration_days: int) -> float:
    """Calculate annualized Sortino ratio (downside deviation)."""
    if not returns or len(returns) < 2:
        return 0.0
    
    mean_return = sum(returns) / len(returns)
    negative_returns = [r for r in returns if r < 0]
    
    if not negative_returns:
        return float('inf') if mean_return > 0 else 0.0
    
    downside_variance = sum(r ** 2 for r in negative_returns) / len(returns)
    downside_std = math.sqrt(downside_variance)
    
    if downside_std == 0:
        return 0.0
    
    periods_per_year = 252 * 24
    annualized_return = mean_return * periods_per_year
    annualized_downside = downside_std * math.sqrt(periods_per_year)
    
    return annualized_return / annualized_downside


def _calculate_exposure(
    trades: list[Trade], 
    start: datetime, 
    end: datetime
) -> float:
    """Calculate percentage of time in market."""
    if not trades:
        return 0.0
    
    total_duration = (end - start).total_seconds()
    if total_duration <= 0:
        return 0.0
    
    in_market_seconds = sum(
        (t.exit_time - t.entry_time).total_seconds() 
        for t in trades
    )
    
    return (in_market_seconds / total_duration) * 100
