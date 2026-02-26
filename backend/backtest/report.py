"""Backtest report generation module.

Generates detailed CSV and console reports for backtest results,
matching the format of surgeshort.py output.
"""

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from rich.console import Console
from rich.table import Table


@dataclass
class TradeDetail:
    """Detailed trade record for reporting."""
    # Basic info
    sequence: int
    symbol: str
    side: str
    
    # Signal info
    signal_time: datetime
    signal_price: Decimal
    surge_ratio: float
    
    # Entry info
    entry_date: str
    entry_time: datetime
    entry_price: Decimal
    entry_rise_pct: float  # Entry price vs signal price
    leverage: int
    position_size: Decimal  # 持仓数量
    position_value: Decimal  # 持仓金额 (仓位价值)
    
    # Optional signal info
    intraday_buy_ratio: float = 0.0
    intraday_sell_ratio: float = 0.0
    buy_acceleration: float = 0.0
    
    # Exit info
    exit_date: Optional[str] = None
    exit_time: Optional[datetime] = None
    exit_price: Optional[Decimal] = None
    exit_reason: Optional[str] = None
    
    # P&L
    pnl: Decimal = Decimal("0")
    pnl_pct: float = 0.0
    cumulative_balance: Optional[Decimal] = None
    
    # Dynamic TP
    strength_2h: str = ""
    strength_12h: str = ""
    tp_pct_used: Optional[float] = None
    
    # Timing
    hold_hours: float = 0.0
    
    # Price stats (optional)
    price_2h_close: Optional[Decimal] = None
    price_2h_rise_pct: Optional[float] = None
    price_2h_max_drop_pct: Optional[float] = None
    price_12h_close: Optional[Decimal] = None
    price_12h_rise_pct: Optional[float] = None
    price_12h_max_drop_pct: Optional[float] = None
    price_24h_close: Optional[Decimal] = None
    price_24h_rise_pct: Optional[float] = None
    price_24h_max_drop_pct: Optional[float] = None
    price_72h_max_drop_pct: Optional[float] = None
    
    # Max movement
    max_drawdown_pct: float = 0.0
    max_up_2h_pct: float = 0.0
    max_up_24h_pct: float = 0.0
    
    # Premium (basis)
    premium_24h_change: Optional[float] = None


@dataclass
class BacktestReportData:
    """All data needed to generate a backtest report."""
    # Summary
    start_date: datetime
    end_date: datetime
    initial_capital: Decimal
    final_capital: Decimal
    
    # Metrics
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    total_pnl: Decimal
    total_return_pct: float
    max_drawdown_pct: float
    profit_factor: float
    avg_trade_pnl: Decimal
    avg_win: Decimal
    avg_loss: Decimal
    best_trade: Decimal
    worst_trade: Decimal
    avg_hold_hours: float
    execution_time: float = 0.0
    
    # Trades
    trades: list[TradeDetail] = field(default_factory=list)
    
    # Dynamic TP stats
    high_tp_count: int = 0  # >10%
    normal_tp_count: int = 0  # <=10%
    stop_loss_count: int = 0
    max_hold_count: int = 0
    force_close_count: int = 0


class BacktestReporter:
    """Generates detailed backtest reports in CSV and console format."""
    
    def __init__(self, data: BacktestReportData):
        self.data = data
        self.console = Console()

    def _format_duration(self, seconds: float) -> str:
        """Format seconds into a human-readable string."""
        if seconds < 60:
            return f"{seconds:.2f}s"
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = seconds % 60
        if h > 0:
            return f"{h}h {m}m {s:.0f}s"
        return f"{m}m {s:.0f}s"
    
    def generate_csv(self, output_dir: Optional[Path] = None, strategy_name: str = "backtest") -> Path:
        """Generate detailed CSV report.
        
        Args:
            output_dir: Directory for output file. Defaults to PROJECT/reports/.
            strategy_name: Name of the strategy for the report filename (default: "backtest").
            
        Returns:
            Path to generated CSV file.
        """
        if output_dir is None:
            # Default to PROJECT_ROOT/reports/
            output_dir = Path(__file__).resolve().parent.parent.parent / "reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
        filename = output_dir / f"{strategy_name}_backtest_{timestamp}.csv"
        
        fieldnames = [
            '序号', '交易对', '卖量暴涨倍数', '当日买量倍数', '当日卖量倍数', 
            '买卖量比值', '买量加速度', '信号时间', '信号价', 
            '建仓时间', '建仓价', '建仓涨幅%',
            '平仓时间', '平仓价', 
            '盈亏金额', '余额', '盈亏百分比', 
            '2小时判断', '12小时判断',
            '平仓原因', '基差变动率%', '杠杆倍数', '持仓数量', '持仓金额',
            '持仓小时数', 
            '2h收盘价', '2h涨幅%', '2h最大跌幅%', 
            '12h收盘价', '12h涨幅%', '12h最大跌幅%', 
            '24h收盘价', '24h涨幅%', '24h最大跌幅%', 
            '72h最大跌幅%',
            '最大跌幅%', '2小时最大涨幅%', '24小时最大涨幅%', '止盈阈值%',
        ]
        
        with open(filename, 'w', newline='', encoding='utf-8-sig') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            
            for trade in self.data.trades:
                row = self._trade_to_row(trade)
                writer.writerow(row)
        
        self.console.print(f"📄 CSV报告已生成: [green]{filename}[/green]")
        return filename
    
    def _trade_to_row(self, trade: TradeDetail) -> dict[str, Any]:
        """Convert TradeDetail to CSV row."""
        # Buy/sell ratio
        bs_ratio = (
            f"{trade.intraday_buy_ratio / trade.intraday_sell_ratio:.3f}"
            if trade.intraday_sell_ratio > 0 else "0.000"
        )
        
        # Entry rise %
        entry_rise = ""
        if trade.signal_price and trade.signal_price > 0:
            pct = float((trade.entry_price - trade.signal_price) / trade.signal_price * 100)
            entry_rise = f"{pct:.2f}%"
        
        # Format times
        signal_time_str = trade.signal_time.strftime('%Y-%m-%d %H:%M:%S')
        entry_time_str = trade.entry_time.strftime('%Y-%m-%d %H:%M:%S')
        exit_time_str = trade.exit_time.strftime('%Y-%m-%d %H:%M:%S') if trade.exit_time else ''
        
        return {
            '序号': trade.sequence,
            '交易对': trade.symbol,
            '卖量暴涨倍数': f"{trade.surge_ratio:.1f}",
            '当日买量倍数': f"{trade.intraday_buy_ratio:.1f}",
            '当日卖量倍数': f"{trade.intraday_sell_ratio:.1f}",
            '买卖量比值': bs_ratio,
            '买量加速度': f"{trade.buy_acceleration:.4f}",
            '信号时间': signal_time_str,
            '信号价': f"{trade.signal_price:.6f}" if trade.signal_price else '',
            '建仓时间': entry_time_str,
            '建仓价': f"{trade.entry_price:.6f}",
            '建仓涨幅%': entry_rise,
            '平仓时间': exit_time_str,
            '平仓价': f"{trade.exit_price:.6f}" if trade.exit_price else '',
            '盈亏金额': f"{trade.pnl:.2f}" if trade.exit_date else '',
            '余额': f"{trade.cumulative_balance:.2f}" if trade.cumulative_balance else '',
            '盈亏百分比': f"{trade.pnl_pct:.2f}%" if trade.exit_date else '',
            '2小时判断': trade.strength_2h,
            '12小时判断': trade.strength_12h,
            '平仓原因': trade.exit_reason or ('holding' if not trade.exit_date else ''),
            '基差变动率%': f"{trade.premium_24h_change:.2f}%" if trade.premium_24h_change is not None else '',
            '杠杆倍数': trade.leverage,
            '持仓数量': f"{trade.position_size:.4f}",
            '持仓金额': f"{trade.position_value:.2f}",
            '持仓小时数': f"{trade.hold_hours:.2f}",
            '2h收盘价': f"{trade.price_2h_close:.6f}" if trade.price_2h_close else '',
            '2h涨幅%': f"{trade.price_2h_rise_pct:.2f}%" if trade.price_2h_rise_pct is not None else '',
            '2h最大跌幅%': f"{trade.price_2h_max_drop_pct:.2f}%" if trade.price_2h_max_drop_pct is not None else '',
            '12h收盘价': f"{trade.price_12h_close:.6f}" if trade.price_12h_close else '',
            '12h涨幅%': f"{trade.price_12h_rise_pct:.2f}%" if trade.price_12h_rise_pct is not None else '',
            '12h最大跌幅%': f"{trade.price_12h_max_drop_pct:.2f}%" if trade.price_12h_max_drop_pct is not None else '',
            '24h收盘价': f"{trade.price_24h_close:.6f}" if trade.price_24h_close else '',
            '24h涨幅%': f"{trade.price_24h_rise_pct:.2f}%" if trade.price_24h_rise_pct is not None else '',
            '24h最大跌幅%': f"{trade.price_24h_max_drop_pct:.2f}%" if trade.price_24h_max_drop_pct is not None else '',
            '72h最大跌幅%': f"{trade.price_72h_max_drop_pct:.2f}%" if trade.price_72h_max_drop_pct is not None else '',
            '最大跌幅%': f"{trade.max_drawdown_pct:.2f}%",
            '2小时最大涨幅%': f"{trade.max_up_2h_pct:.2f}%",
            '24小时最大涨幅%': f"{trade.max_up_24h_pct:.2f}%",
            '止盈阈值%': f"{trade.tp_pct_used:.1f}%" if trade.tp_pct_used else '',
        }
    
    def print_summary(self) -> None:
        """Print summary report to console."""
        d = self.data
        
        self.console.print(f"\n{'='*80}")
        self.console.print("[bold cyan]📊 回测结果汇总[/bold cyan]")
        self.console.print("="*80)
        
        # Basic metrics
        self.console.print(f"\n[bold]基本信息[/bold]")
        self.console.print(f"  回测区间: {d.start_date.strftime('%Y-%m-%d')} ~ {d.end_date.strftime('%Y-%m-%d')}")
        self.console.print(f"  初始资金: ${d.initial_capital:,.2f}")
        self.console.print(f"  最终资金: ${d.final_capital:,.2f}")
        self.console.print(f"  总收益: [{'green' if d.total_pnl >= 0 else 'red'}]${d.total_pnl:+,.2f} ({d.total_return_pct:+.2f}%)[/]")
        
        # Trade stats
        self.console.print(f"\n[bold]交易统计[/bold]")
        self.console.print(f"  总交易次数: {d.total_trades}")
        self.console.print(f"  盈利次数: [green]{d.winning_trades}[/green]")
        self.console.print(f"  亏损次数: [red]{d.losing_trades}[/red]")
        self.console.print(f"  胜率: {d.win_rate:.1f}%")
        self.console.print(f"  盈亏比: {d.profit_factor:.2f}")
        
        # Trade P&L
        self.console.print(f"\n[bold]盈亏分析[/bold]")
        self.console.print(f"  平均每笔盈亏: ${d.avg_trade_pnl:,.2f}")
        self.console.print(f"  平均盈利: [green]${d.avg_win:,.2f}[/green]")
        self.console.print(f"  平均亏损: [red]${d.avg_loss:,.2f}[/red]")
        self.console.print(f"  最大单笔盈利: [green]${d.best_trade:,.2f}[/green]")
        self.console.print(f"  最大单笔亏损: [red]${d.worst_trade:,.2f}[/red]")
        
        # Risk
        self.console.print(f"\n[bold]风险指标[/bold]")
        self.console.print(f"  最大回撤: [red]{d.max_drawdown_pct:.2f}%[/red]")
        self.console.print(f"  平均持仓时间: {d.avg_hold_hours:.1f} 小时")

        # Runtime
        if d.execution_time > 0:
            self.console.print(f"\n[bold]运行参数[/bold]")
            self.console.print(f"  回测耗时: {self._format_duration(d.execution_time)}")
        
        # Dynamic TP stats
        if d.high_tp_count > 0 or d.normal_tp_count > 0:
            self.console.print(f"\n[bold]止盈统计[/bold]")
            total_closed = d.high_tp_count + d.normal_tp_count + d.stop_loss_count + d.max_hold_count + d.force_close_count
            if total_closed > 0:
                self.console.print(f"  动态止盈(>10%): {d.high_tp_count}次 ({d.high_tp_count/total_closed*100:.1f}%)")
                self.console.print(f"  普通止盈(≤10%): {d.normal_tp_count}次 ({d.normal_tp_count/total_closed*100:.1f}%)")
                self.console.print(f"  止损: {d.stop_loss_count}次 ({d.stop_loss_count/total_closed*100:.1f}%)")
                self.console.print(f"  超时平仓: {d.max_hold_count}次 ({d.max_hold_count/total_closed*100:.1f}%)")
                if d.force_close_count > 0:
                    self.console.print(f"  强制平仓: {d.force_close_count}次 ({d.force_close_count/total_closed*100:.1f}%)")
    
    def print_trades_table(self, limit: int = 20) -> None:
        """Print trades table to console.
        
        Args:
            limit: Maximum number of trades to show
        """
        self.console.print(f"\n{'='*80}")
        self.console.print(f"[bold cyan]📋 详细交易记录 (前{limit}条)[/bold cyan]")
        self.console.print("-"*120)
        
        table = Table(show_header=True, header_style="bold magenta")
        table.add_column("序号", width=4)
        table.add_column("交易对", width=14)
        table.add_column("卖量倍数", width=8)
        table.add_column("建仓日期", width=10)
        table.add_column("建仓价", width=10, justify="right")
        table.add_column("平仓日期", width=10)
        table.add_column("平仓价", width=10, justify="right")
        table.add_column("盈亏", width=10, justify="right")
        table.add_column("持仓小时", width=8, justify="right")
        table.add_column("平仓原因", width=12)
        
        for trade in self.data.trades[:limit]:
            pnl_str = f"${trade.pnl:+.2f}" if trade.exit_date else "-"
            pnl_style = "green" if trade.pnl > 0 else ("red" if trade.pnl < 0 else "")
            
            table.add_row(
                str(trade.sequence),
                trade.symbol,
                f"{trade.surge_ratio:.1f}x",
                trade.entry_date,
                f"{trade.entry_price:.4f}",
                trade.exit_date or "-",
                f"{trade.exit_price:.4f}" if trade.exit_price else "-",
                f"[{pnl_style}]{pnl_str}[/{pnl_style}]" if pnl_style else pnl_str,
                f"{trade.hold_hours:.1f}",
                trade.exit_reason or "holding",
            )
        
        self.console.print(table)
        
        if len(self.data.trades) > limit:
            self.console.print(f"\n... 还有 {len(self.data.trades) - limit} 条交易记录, 详见CSV报告")
    
    def generate_full_report(self, output_dir: Optional[Path] = None, strategy_name: str = "backtest") -> Path:
        """Generate full report with console output and CSV.
        
        Args:
            output_dir: Directory for CSV file
            strategy_name: Name of the strategy for the report filename
            
        Returns:
            Path to CSV file
        """
        self.print_summary()
        self.print_trades_table()
        return self.generate_csv(output_dir, strategy_name)
