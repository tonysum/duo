"""Backtest engine module."""

try:
    from backend.backtest.engine import BacktestEngine
    from backend.backtest.config import BacktestConfig
    from backend.backtest.metrics import BacktestMetrics, calculate_metrics

    __all__ = [
        "BacktestEngine",
        "BacktestConfig",
        "BacktestMetrics",
        "calculate_metrics",
    ]
except ModuleNotFoundError:
    # polars or other optional dependency not installed; legacy engine unavailable.
    __all__ = []
