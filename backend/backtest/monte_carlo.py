"""Monte Carlo simulation for strategy risk analysis.

Monte Carlo simulation helps assess the statistical robustness of a strategy
by generating thousands of possible equity curves through resampling or
shuffling of historical trades.

This provides confidence intervals and probability distributions for key metrics.
"""

import random
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional
import math

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn
from rich.table import Table
from rich.panel import Panel

from backend.backtest.metrics import BacktestMetrics


@dataclass
class MonteCarloResult:
    """Results from Monte Carlo simulation."""
    
    # Configuration
    n_simulations: int
    method: str  # "shuffle" or "resample"
    original_metrics: BacktestMetrics
    
    # Simulated distributions
    final_equities: list[float] = field(default_factory=list)
    total_returns: list[float] = field(default_factory=list)
    max_drawdowns: list[float] = field(default_factory=list)
    sharpe_ratios: list[float] = field(default_factory=list)
    
    # Statistics
    @property
    def return_mean(self) -> float:
        return sum(self.total_returns) / len(self.total_returns) if self.total_returns else 0
    
    @property
    def return_std(self) -> float:
        if len(self.total_returns) < 2:
            return 0
        mean = self.return_mean
        variance = sum((x - mean) ** 2 for x in self.total_returns) / (len(self.total_returns) - 1)
        return math.sqrt(variance)
    
    @property
    def return_median(self) -> float:
        if not self.total_returns:
            return 0
        sorted_returns = sorted(self.total_returns)
        n = len(sorted_returns)
        if n % 2 == 0:
            return (sorted_returns[n//2 - 1] + sorted_returns[n//2]) / 2
        return sorted_returns[n//2]
    
    @property
    def dd_mean(self) -> float:
        return sum(self.max_drawdowns) / len(self.max_drawdowns) if self.max_drawdowns else 0
    
    @property
    def dd_worst(self) -> float:
        return max(self.max_drawdowns) if self.max_drawdowns else 0
    
    @property
    def sharpe_mean(self) -> float:
        return sum(self.sharpe_ratios) / len(self.sharpe_ratios) if self.sharpe_ratios else 0
    
    def percentile(self, data: list[float], p: float) -> float:
        """Calculate percentile of data."""
        if not data:
            return 0
        sorted_data = sorted(data)
        k = (len(sorted_data) - 1) * p / 100
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_data[int(k)]
        return sorted_data[int(f)] * (c - k) + sorted_data[int(c)] * (k - f)
    
    def return_percentile(self, p: float) -> float:
        return self.percentile(self.total_returns, p)
    
    def dd_percentile(self, p: float) -> float:
        return self.percentile(self.max_drawdowns, p)
    
    def equity_percentile(self, p: float) -> float:
        return self.percentile(self.final_equities, p)
    
    @property
    def probability_of_profit(self) -> float:
        """Probability of positive return."""
        profitable = sum(1 for r in self.total_returns if r > 0)
        return (profitable / len(self.total_returns) * 100) if self.total_returns else 0
    
    @property
    def probability_of_ruin(self) -> float:
        """Probability of losing more than 50% (ruin threshold)."""
        ruined = sum(1 for r in self.total_returns if r < -50)
        return (ruined / len(self.total_returns) * 100) if self.total_returns else 0
    
    @property
    def risk_of_ruin(self) -> float:
        """Probability of max drawdown exceeding 50%."""
        severe = sum(1 for dd in self.max_drawdowns if dd > 50)
        return (severe / len(self.max_drawdowns) * 100) if self.max_drawdowns else 0
    
    def print_summary(self, console: Optional[Console] = None) -> None:
        """Print Monte Carlo simulation summary."""
        console = console or Console()
        
        orig = self.original_metrics
        
        console.print(f"\n[bold]🎲 Monte Carlo Simulation Results[/bold]")
        console.print(f"  Simulations: {self.n_simulations:,}")
        console.print(f"  Method: {self.method}")
        console.print(f"  Original trades: {orig.total_trades}")
        
        # Comparison table
        console.print(f"\n[bold]Performance Comparison:[/bold]")
        table = Table()
        table.add_column("Metric", style="cyan")
        table.add_column("Original", justify="right")
        table.add_column("MC Mean", justify="right")
        table.add_column("MC Median", justify="right")
        table.add_column("5th %ile", justify="right", style="red")
        table.add_column("95th %ile", justify="right", style="green")
        
        # Return row
        orig_ret = float(orig.total_return)
        table.add_row(
            "Total Return",
            f"{orig_ret:+.2f}%",
            f"{self.return_mean:+.2f}%",
            f"{self.return_median:+.2f}%",
            f"{self.return_percentile(5):+.2f}%",
            f"{self.return_percentile(95):+.2f}%",
        )
        
        # Drawdown row
        orig_dd = float(orig.max_drawdown)
        table.add_row(
            "Max Drawdown",
            f"{orig_dd:.2f}%",
            f"{self.dd_mean:.2f}%",
            f"{self.percentile(self.max_drawdowns, 50):.2f}%",
            f"{self.dd_percentile(5):.2f}%",
            f"{self.dd_percentile(95):.2f}%",
        )
        
        # Sharpe row
        table.add_row(
            "Sharpe Ratio",
            f"{orig.sharpe_ratio:.2f}",
            f"{self.sharpe_mean:.2f}",
            f"{self.percentile(self.sharpe_ratios, 50):.2f}",
            f"{self.percentile(self.sharpe_ratios, 5):.2f}",
            f"{self.percentile(self.sharpe_ratios, 95):.2f}",
        )
        
        # Final equity row
        orig_equity = float(orig.final_capital)
        table.add_row(
            "Final Equity",
            f"${orig_equity:,.0f}",
            f"${sum(self.final_equities)/len(self.final_equities):,.0f}",
            f"${self.equity_percentile(50):,.0f}",
            f"${self.equity_percentile(5):,.0f}",
            f"${self.equity_percentile(95):,.0f}",
        )
        
        console.print(table)
        
        # Risk metrics
        console.print(f"\n[bold]Risk Analysis:[/bold]")
        
        pop = self.probability_of_profit
        pop_color = "green" if pop >= 60 else "yellow" if pop >= 50 else "red"
        console.print(f"  Probability of Profit: [{pop_color}]{pop:.1f}%[/{pop_color}]")
        
        ror = self.risk_of_ruin
        ror_color = "green" if ror < 5 else "yellow" if ror < 15 else "red"
        console.print(f"  Risk of Ruin (DD>50%): [{ror_color}]{ror:.1f}%[/{ror_color}]")
        
        por = self.probability_of_ruin
        por_color = "green" if por < 5 else "yellow" if por < 15 else "red"
        console.print(f"  Prob. of Loss >50%: [{por_color}]{por:.1f}%[/{por_color}]")
        
        # Confidence intervals
        console.print(f"\n[bold]90% Confidence Intervals:[/bold]")
        console.print(f"  Return: [{self.return_percentile(5):+.2f}%, {self.return_percentile(95):+.2f}%]")
        console.print(f"  Max DD: [{self.dd_percentile(5):.2f}%, {self.dd_percentile(95):.2f}%]")
        console.print(f"  Final Equity: [${self.equity_percentile(5):,.0f}, ${self.equity_percentile(95):,.0f}]")
        
        # Distribution visualization (simple histogram)
        console.print(f"\n[bold]Return Distribution:[/bold]")
        self._print_histogram(console)
    
    def _print_histogram(self, console: Console, bins: int = 20, width: int = 50) -> None:
        """Print ASCII histogram of returns."""
        if not self.total_returns:
            return
        
        min_ret = min(self.total_returns)
        max_ret = max(self.total_returns)
        
        if max_ret == min_ret:
            return
        
        bin_width = (max_ret - min_ret) / bins
        bin_counts = [0] * bins
        
        for ret in self.total_returns:
            bin_idx = min(int((ret - min_ret) / bin_width), bins - 1)
            bin_counts[bin_idx] += 1
        
        max_count = max(bin_counts)
        
        for i, count in enumerate(bin_counts):
            bin_start = min_ret + i * bin_width
            bar_len = int(count / max_count * width) if max_count > 0 else 0
            
            # Color based on positive/negative
            if bin_start >= 0:
                bar = "█" * bar_len
                color = "green"
            else:
                bar = "█" * bar_len
                color = "red"
            
            console.print(f"  {bin_start:>7.1f}% │[{color}]{bar}[/{color}] {count}")


class MonteCarloSimulator:
    """Monte Carlo simulator for backtesting.
    
    Generates multiple equity curves by resampling or shuffling trades
    to assess strategy robustness and risk.
    
    Methods:
        - shuffle: Randomly reorder trades (preserves trade characteristics)
        - resample: Bootstrap resampling with replacement
    
    Example:
        simulator = MonteCarloSimulator(metrics)
        result = simulator.run(n_simulations=1000)
        result.print_summary()
    """
    
    def __init__(self, metrics: BacktestMetrics):
        """Initialize simulator.
        
        Args:
            metrics: BacktestMetrics from a completed backtest
        """
        self.metrics = metrics
        self.console = Console()
        
        # Extract trade PnLs from equity curve
        self._trade_pnls = self._extract_trade_pnls()
    
    def _extract_trade_pnls(self) -> list[float]:
        """Extract individual trade PnLs from equity curve changes."""
        equity_curve = self.metrics.equity_curve
        if len(equity_curve) < 2:
            return []
        
        # Calculate period-by-period returns
        pnls = []
        prev_equity = float(equity_curve[0][1])
        
        for _, equity in equity_curve[1:]:
            current = float(equity)
            pnl_pct = (current - prev_equity) / prev_equity * 100 if prev_equity > 0 else 0
            if abs(pnl_pct) > 0.001:  # Filter out near-zero changes
                pnls.append(pnl_pct)
            prev_equity = current
        
        return pnls
    
    def _simulate_equity_curve(
        self,
        trade_pnls: list[float],
        initial_capital: float,
    ) -> tuple[float, float, float]:
        """Simulate a single equity curve.
        
        Returns:
            (final_equity, total_return_pct, max_drawdown_pct)
        """
        if not trade_pnls:
            return initial_capital, 0.0, 0.0
        
        equity = initial_capital
        peak = equity
        max_dd = 0.0
        
        for pnl_pct in trade_pnls:
            equity *= (1 + pnl_pct / 100)
            
            if equity > peak:
                peak = equity
            
            dd = (peak - equity) / peak * 100 if peak > 0 else 0
            max_dd = max(max_dd, dd)
        
        total_return = (equity - initial_capital) / initial_capital * 100
        
        return equity, total_return, max_dd
    
    def _calculate_sharpe(self, returns: list[float], periods_per_year: int = 252) -> float:
        """Calculate Sharpe ratio from returns."""
        if len(returns) < 2:
            return 0.0
        
        mean_ret = sum(returns) / len(returns)
        variance = sum((r - mean_ret) ** 2 for r in returns) / (len(returns) - 1)
        std_ret = math.sqrt(variance) if variance > 0 else 0
        
        if std_ret == 0:
            return 0.0
        
        # Annualize
        annualized_return = mean_ret * periods_per_year
        annualized_std = std_ret * math.sqrt(periods_per_year)
        
        return annualized_return / annualized_std if annualized_std > 0 else 0
    
    def run(
        self,
        n_simulations: int = 1000,
        method: str = "shuffle",
    ) -> MonteCarloResult:
        """Run Monte Carlo simulation.
        
        Args:
            n_simulations: Number of simulations to run
            method: "shuffle" (reorder trades) or "resample" (bootstrap)
            
        Returns:
            MonteCarloResult with simulation statistics
        """
        self.console.print(f"\n[bold]🎲 Monte Carlo Simulation[/bold]")
        self.console.print(f"  Simulations: {n_simulations:,}")
        self.console.print(f"  Method: {method}")
        self.console.print(f"  Trade samples: {len(self._trade_pnls)}")
        self.console.print()
        
        initial_capital = float(self.metrics.initial_capital)
        
        result = MonteCarloResult(
            n_simulations=n_simulations,
            method=method,
            original_metrics=self.metrics,
        )
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
        ) as progress:
            task = progress.add_task("Simulating...", total=n_simulations)
            
            for _ in range(n_simulations):
                # Generate shuffled/resampled trades
                if method == "resample":
                    # Bootstrap: sample with replacement
                    sim_trades = random.choices(self._trade_pnls, k=len(self._trade_pnls))
                else:
                    # Shuffle: random permutation
                    sim_trades = self._trade_pnls.copy()
                    random.shuffle(sim_trades)
                
                # Simulate equity curve
                final_eq, total_ret, max_dd = self._simulate_equity_curve(
                    sim_trades, initial_capital
                )
                
                # Calculate Sharpe
                sharpe = self._calculate_sharpe(sim_trades)
                
                # Store results
                result.final_equities.append(final_eq)
                result.total_returns.append(total_ret)
                result.max_drawdowns.append(max_dd)
                result.sharpe_ratios.append(sharpe)
                
                progress.advance(task)
        
        return result
