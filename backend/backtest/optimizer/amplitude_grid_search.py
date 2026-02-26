"""AmplitudeGridSearch — grid search optimizer for amplitude strategy parameters.

Uses native AmplitudeStrategy (on_bar state machine) via BacktestEngine.
Adding a new parameter is a single line in AmplitudeStrategy.param_space().
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from .grid_search import GridSearchOptimizer, GridSearchResult, default_score
from .walk_forward import WalkForwardOptimizer, WalkForwardResult
from ..core.result import RunResult


class AmplitudeGridSearch(GridSearchOptimizer):
    """Grid search for AmplitudeStrategy — thin wrapper over GridSearchOptimizer."""

    def __init__(
        self,
        symbol:          str,
        start:           datetime,
        end:             datetime,
        initial_capital: float = 10_000.0,
        # Backwards-compat shorthand
        cooling_values:  list | None = None,
        consol_values:   list | None = None,
        lookback_values: list | None = None,
        param_overrides: dict | None = None,
        scoring_fn:      Callable[[RunResult], float] | None = None,
        verbose:         bool = True,
    ) -> None:
        from backend.backtest.strategies.amplitude_strategy import AmplitudeStrategy
        from backend.backtest.brokers.fivemin_broker import FiveMinBroker
        from backend.backtest.feeds.postgres_feed import PostgresDataFeed

        overrides: dict = {}
        if cooling_values  is not None:
            overrides["cooling_period_hours"]    = cooling_values
        if consol_values   is not None:
            overrides["consolidation_threshold"] = consol_values
        if lookback_values is not None:
            overrides["weekly_lookback_days"]    = lookback_values
        if param_overrides:
            overrides.update(param_overrides)

        feed = PostgresDataFeed()
        # Pass FiveMinBroker via broker_cls + broker_kwargs so GridSearchOptimizer
        # can instantiate a fresh broker for every combo
        super().__init__(
            strategy_cls    = AmplitudeStrategy,
            feed            = feed,
            broker_cls      = FiveMinBroker,
            broker_kwargs   = {"feed_5m": feed},   # reuse same feed for 5m drill-down
            symbol          = symbol,
            start           = start,
            end             = end,
            initial_capital = initial_capital,
            param_overrides = overrides or None,
            scoring_fn      = scoring_fn or default_score,
            verbose         = verbose,
        )


class AmplitudeWalkForward(WalkForwardOptimizer):
    """Walk-Forward optimizer for AmplitudeStrategy."""

    def __init__(
        self,
        symbol:          str,
        train_start:     datetime,
        train_end:       datetime,
        test_start:      datetime,
        test_end:        datetime | None = None,
        initial_capital: float = 10_000.0,
        cooling_values:  list | None = None,
        consol_values:   list | None = None,
        lookback_values: list | None = None,
        param_overrides: dict | None = None,
        top_n:           int  = 10,
        scoring_fn:      Callable[[RunResult], float] | None = None,
        verbose:         bool = True,
    ) -> None:
        from backend.backtest.strategies.amplitude_strategy import AmplitudeStrategy
        from backend.backtest.brokers.fivemin_broker import FiveMinBroker
        from backend.backtest.feeds.postgres_feed import PostgresDataFeed

        overrides: dict = {}
        if cooling_values  is not None:
            overrides["cooling_period_hours"]    = cooling_values
        if consol_values   is not None:
            overrides["consolidation_threshold"] = consol_values
        if lookback_values is not None:
            overrides["weekly_lookback_days"]    = lookback_values
        if param_overrides:
            overrides.update(param_overrides)

        feed = PostgresDataFeed()
        super().__init__(
            strategy_cls    = AmplitudeStrategy,
            feed            = feed,
            broker_cls      = FiveMinBroker,
            broker_kwargs   = {"feed_5m": feed},
            symbol          = symbol,
            train_start     = train_start,
            train_end       = train_end,
            test_start      = test_start,
            test_end        = test_end or datetime.now(tz=timezone.utc),
            initial_capital = initial_capital,
            top_n           = top_n,
            param_overrides = overrides or None,
            scoring_fn      = scoring_fn or default_score,
            verbose         = verbose,
        )
