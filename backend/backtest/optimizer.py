"""Strategy parameter optimization.

Provides grid search and genetic algorithm optimization for finding
optimal strategy parameters.
"""

import itertools
import random
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Callable, Optional, Type
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TaskProgressColumn
from rich.table import Table

from backend.core.params import ParameterRange
from backend.backtest.config import BacktestConfig
from backend.backtest.engine import BacktestEngine, DataSource
from backend.backtest.metrics import BacktestMetrics
from backend.strategies.base import BaseStrategy


class OptimizationMetric(str, Enum):
    """Metrics to optimize for."""
    TOTAL_RETURN = "total_return"
    SHARPE_RATIO = "sharpe_ratio"
    SORTINO_RATIO = "sortino_ratio"
    CALMAR_RATIO = "calmar_ratio"
    PROFIT_FACTOR = "profit_factor"
    WIN_RATE = "win_rate"
    MAX_DRAWDOWN = "max_drawdown"  # Minimize


@dataclass
class OptimizationResult:
    """Result of a single optimization run."""
    params: dict[str, Any]
    metrics: BacktestMetrics
    score: float
    
    def __lt__(self, other: "OptimizationResult") -> bool:
        return self.score < other.score


@dataclass
class OptimizationSummary:
    """Summary of optimization results."""
    best_result: OptimizationResult
    all_results: list[OptimizationResult]
    total_combinations: int
    completed_combinations: int
    optimization_metric: OptimizationMetric
    duration_seconds: float
    
    def top_n(self, n: int = 10) -> list[OptimizationResult]:
        """Get top N results."""
        sorted_results = sorted(self.all_results, reverse=True)
        return sorted_results[:n]
    
    def print_summary(self, console: Optional[Console] = None, top_n: int = 10) -> None:
        """Print optimization summary."""
        console = console or Console()
        
        console.print(f"\n[bold]📊 Optimization Summary[/bold]")
        console.print(f"  Metric: [cyan]{self.optimization_metric.value}[/cyan]")
        console.print(f"  Combinations tested: {self.completed_combinations}/{self.total_combinations}")
        console.print(f"  Duration: {self.duration_seconds:.1f}s")
        
        # Best result
        console.print(f"\n[bold green]🏆 Best Parameters:[/bold green]")
        for k, v in self.best_result.params.items():
            console.print(f"  {k}: [cyan]{v}[/cyan]")
        console.print(f"  Score ({self.optimization_metric.value}): [green]{self.best_result.score:.4f}[/green]")
        console.print(f"  Return: {self.best_result.metrics.total_return:+.2f}%")
        console.print(f"  Sharpe: {self.best_result.metrics.sharpe_ratio:.2f}")
        console.print(f"  Max DD: {self.best_result.metrics.max_drawdown:.2f}%")
        
        # Top N table
        console.print(f"\n[bold]📋 Top {top_n} Results:[/bold]")
        table = Table()
        table.add_column("#", style="dim")
        
        # Add param columns
        param_names = list(self.best_result.params.keys())
        for name in param_names:
            table.add_column(name, style="cyan")
        
        table.add_column("Return %", justify="right", style="green")
        table.add_column("Sharpe", justify="right")
        table.add_column("Max DD %", justify="right", style="red")
        table.add_column("Score", justify="right", style="yellow")
        
        for i, result in enumerate(self.top_n(top_n), 1):
            row = [str(i)]
            row.extend(str(result.params[k]) for k in param_names)
            row.extend([
                f"{result.metrics.total_return:+.2f}",
                f"{result.metrics.sharpe_ratio:.2f}",
                f"{result.metrics.max_drawdown:.2f}",
                f"{result.score:.4f}",
            ])
            table.add_row(*row)
        
        console.print(table)


def _get_metric_value(metrics: BacktestMetrics, metric: OptimizationMetric) -> float:
    """Extract metric value from BacktestMetrics."""
    mapping = {
        OptimizationMetric.TOTAL_RETURN: float(metrics.total_return),
        OptimizationMetric.SHARPE_RATIO: metrics.sharpe_ratio,
        OptimizationMetric.SORTINO_RATIO: metrics.sortino_ratio,
        OptimizationMetric.CALMAR_RATIO: metrics.calmar_ratio,
        OptimizationMetric.PROFIT_FACTOR: float(metrics.profit_factor),
        OptimizationMetric.WIN_RATE: metrics.win_rate,
        OptimizationMetric.MAX_DRAWDOWN: -float(metrics.max_drawdown),  # Negate to maximize
    }
    return mapping[metric]


class GridSearchOptimizer:
    """Grid search optimizer for strategy parameters.
    
    Exhaustively searches all parameter combinations.
    
    Example:
        optimizer = GridSearchOptimizer(
            strategy_class=SMACrossStrategy,
            param_ranges=[
                ParameterRange("fast_period", 5, 20, 5, int),
                ParameterRange("slow_period", 20, 50, 10, int),
            ],
            backtest_config=config,
        )
        summary = optimizer.run(metric=OptimizationMetric.SHARPE_RATIO)
        summary.print_summary()
    """
    
    def __init__(
        self,
        strategy_class: Type[BaseStrategy],
        param_ranges: list[ParameterRange],
        backtest_config: BacktestConfig,
        data_source: DataSource = DataSource.AUTO,
        n_jobs: int = 1,
    ):
        """Initialize optimizer.
        
        Args:
            strategy_class: Strategy class to optimize
            param_ranges: List of parameter ranges to search
            backtest_config: Backtest configuration
            data_source: Data source for backtests
            n_jobs: Number of parallel jobs (1 = sequential)
        """
        self.strategy_class = strategy_class
        self.param_ranges = param_ranges
        self.backtest_config = backtest_config
        self.data_source = data_source
        self.n_jobs = n_jobs if n_jobs > 0 else multiprocessing.cpu_count()
        self.console = Console()
    
    def _generate_combinations(self) -> list[dict[str, Any]]:
        """Generate all parameter combinations."""
        param_names = [p.name for p in self.param_ranges]
        param_values = [p.values() for p in self.param_ranges]
        
        combinations = []
        for values in itertools.product(*param_values):
            combinations.append(dict(zip(param_names, values)))
        
        return combinations
    
    def _run_single(self, params: dict[str, Any]) -> Optional[OptimizationResult]:
        """Run a single backtest with given parameters."""
        try:
            strategy = self.strategy_class(**params)
            engine = BacktestEngine(
                config=self.backtest_config,
                verbose=False,
                data_source=self.data_source,
            )
            metrics = engine.run(strategy)
            return OptimizationResult(params=params, metrics=metrics, score=0.0)
        except Exception as e:
            return None
    
    def run(
        self,
        metric: OptimizationMetric = OptimizationMetric.SHARPE_RATIO,
    ) -> OptimizationSummary:
        """Run grid search optimization.
        
        Args:
            metric: Metric to optimize for
            
        Returns:
            OptimizationSummary with all results
        """
        import time
        start_time = time.time()
        
        combinations = self._generate_combinations()
        total = len(combinations)
        
        self.console.print(f"\n[bold]🔍 Grid Search Optimization[/bold]")
        self.console.print(f"  Strategy: [cyan]{self.strategy_class.__name__}[/cyan]")
        self.console.print(f"  Parameters: {[p.name for p in self.param_ranges]}")
        self.console.print(f"  Total combinations: [yellow]{total:,}[/yellow]")
        self.console.print(f"  Optimizing for: [cyan]{metric.value}[/cyan]")
        self.console.print()
        
        results: list[OptimizationResult] = []
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            console=self.console,
        ) as progress:
            task = progress.add_task("Optimizing...", total=total)
            
            for params in combinations:
                result = self._run_single(params)
                if result:
                    result.score = _get_metric_value(result.metrics, metric)
                    results.append(result)
                progress.advance(task)
        
        # Sort by score (descending)
        results.sort(reverse=True)
        
        duration = time.time() - start_time
        
        if not results:
            raise ValueError("Optimization failed: no valid results. Check strategy and parameters.")
        
        summary = OptimizationSummary(
            best_result=results[0],
            all_results=results,
            total_combinations=total,
            completed_combinations=len(results),
            optimization_metric=metric,
            duration_seconds=duration,
        )
        
        return summary


class GeneticOptimizer:
    """Genetic algorithm optimizer for strategy parameters.
    
    Uses evolutionary algorithms to find optimal parameters efficiently
    when the search space is large.
    
    Example:
        optimizer = GeneticOptimizer(
            strategy_class=SMACrossStrategy,
            param_ranges=[
                ParameterRange("fast_period", 5, 50, 1, int),
                ParameterRange("slow_period", 20, 200, 1, int),
            ],
            backtest_config=config,
            population_size=50,
            generations=20,
        )
        summary = optimizer.run(metric=OptimizationMetric.SHARPE_RATIO)
    """
    
    def __init__(
        self,
        strategy_class: Type[BaseStrategy],
        param_ranges: list[ParameterRange],
        backtest_config: BacktestConfig,
        data_source: DataSource = DataSource.AUTO,
        population_size: int = 50,
        generations: int = 20,
        mutation_rate: float = 0.1,
        crossover_rate: float = 0.8,
        elite_size: int = 5,
    ):
        """Initialize genetic optimizer.
        
        Args:
            strategy_class: Strategy class to optimize
            param_ranges: List of parameter ranges
            backtest_config: Backtest configuration
            data_source: Data source for backtests
            population_size: Number of individuals per generation
            generations: Number of generations to evolve
            mutation_rate: Probability of mutation
            crossover_rate: Probability of crossover
            elite_size: Number of top individuals to preserve
        """
        self.strategy_class = strategy_class
        self.param_ranges = param_ranges
        self.backtest_config = backtest_config
        self.data_source = data_source
        self.population_size = population_size
        self.generations = generations
        self.mutation_rate = mutation_rate
        self.crossover_rate = crossover_rate
        self.elite_size = elite_size
        self.console = Console()
    
    def _random_individual(self) -> dict[str, Any]:
        """Create a random individual."""
        return {
            p.name: random.choice(p.values())
            for p in self.param_ranges
        }
    
    def _mutate(self, individual: dict[str, Any]) -> dict[str, Any]:
        """Mutate an individual."""
        mutated = individual.copy()
        for p in self.param_ranges:
            if random.random() < self.mutation_rate:
                mutated[p.name] = random.choice(p.values())
        return mutated
    
    def _crossover(self, parent1: dict[str, Any], parent2: dict[str, Any]) -> dict[str, Any]:
        """Crossover two parents to create a child."""
        child = {}
        for p in self.param_ranges:
            child[p.name] = random.choice([parent1[p.name], parent2[p.name]])
        return child
    
    def _select_parents(self, population: list[OptimizationResult]) -> tuple[dict, dict]:
        """Tournament selection."""
        tournament_size = 3
        tournament = random.sample(population, min(tournament_size, len(population)))
        tournament.sort(reverse=True)
        parent1 = tournament[0].params
        
        tournament = random.sample(population, min(tournament_size, len(population)))
        tournament.sort(reverse=True)
        parent2 = tournament[0].params
        
        return parent1, parent2
    
    def _evaluate(self, params: dict[str, Any], metric: OptimizationMetric) -> Optional[OptimizationResult]:
        """Evaluate an individual."""
        try:
            strategy = self.strategy_class(**params)
            engine = BacktestEngine(
                config=self.backtest_config,
                verbose=False,
                data_source=self.data_source,
            )
            metrics = engine.run(strategy)
            score = _get_metric_value(metrics, metric)
            return OptimizationResult(params=params, metrics=metrics, score=score)
        except Exception:
            return None
    
    def run(
        self,
        metric: OptimizationMetric = OptimizationMetric.SHARPE_RATIO,
    ) -> OptimizationSummary:
        """Run genetic algorithm optimization.
        
        Args:
            metric: Metric to optimize for
            
        Returns:
            OptimizationSummary with all results
        """
        import time
        start_time = time.time()
        
        self.console.print(f"\n[bold]🧬 Genetic Algorithm Optimization[/bold]")
        self.console.print(f"  Strategy: [cyan]{self.strategy_class.__name__}[/cyan]")
        self.console.print(f"  Population: {self.population_size}, Generations: {self.generations}")
        self.console.print(f"  Optimizing for: [cyan]{metric.value}[/cyan]")
        self.console.print()
        
        all_results: list[OptimizationResult] = []
        
        # Initialize population
        population: list[OptimizationResult] = []
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
        ) as progress:
            # Initial population
            init_task = progress.add_task("Initializing population...", total=self.population_size)
            for _ in range(self.population_size):
                params = self._random_individual()
                result = self._evaluate(params, metric)
                if result:
                    population.append(result)
                    all_results.append(result)
                progress.advance(init_task)
            
            # Evolution
            gen_task = progress.add_task("Evolving...", total=self.generations)
            
            for gen in range(self.generations):
                population.sort(reverse=True)
                
                # Keep elite
                new_population = population[:self.elite_size]
                
                # Create new individuals
                while len(new_population) < self.population_size:
                    if random.random() < self.crossover_rate and len(population) >= 2:
                        parent1, parent2 = self._select_parents(population)
                        child_params = self._crossover(parent1, parent2)
                    else:
                        child_params = self._random_individual()
                    
                    child_params = self._mutate(child_params)
                    result = self._evaluate(child_params, metric)
                    
                    if result:
                        new_population.append(result)
                        all_results.append(result)
                
                population = new_population
                
                # Print generation stats
                best = max(population)
                progress.console.print(
                    f"  Gen {gen+1:3d}: Best={best.score:.4f}, "
                    f"Return={best.metrics.total_return:+.2f}%"
                )
                progress.advance(gen_task)
        
        # Get best result overall
        all_results.sort(reverse=True)
        
        duration = time.time() - start_time
        
        # Count unique combinations tested
        unique_params = set(tuple(sorted(r.params.items())) for r in all_results)
        
        if not all_results:
            raise ValueError("Optimization failed: no valid results. Check strategy and parameters.")
        
        summary = OptimizationSummary(
            best_result=all_results[0],
            all_results=all_results,
            total_combinations=len(unique_params),
            completed_combinations=len(unique_params),
            optimization_metric=metric,
            duration_seconds=duration,
        )
        
        return summary
