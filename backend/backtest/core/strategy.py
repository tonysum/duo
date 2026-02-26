"""Strategy — abstract base class for all backtest strategies."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .bar import Bar
    from .account import AccountView
    from .order import Order, Trade


@dataclass
class BacktestContext:
    """Immutable context injected into Strategy.on_start() / on_end()."""

    symbol:    str
    timeframe: str
    start:     datetime
    end:       datetime
    params:    dict = field(default_factory=dict)  # active parameter set


class Strategy(ABC):
    """Base class for all backtest strategies.

    Minimum implementation
    ----------------------
    Subclass and override **on_bar()** only::

        class MyCrossStrategy(Strategy):
            def __init__(self, fast=10, slow=50):
                self.fast = fast
                self.slow = slow

            def on_bar(self, bar, account):
                # compute indicators, return Order list or []
                return []

    Parameter optimisation
    ----------------------
    Override **param_space()** to enable automatic grid search::

        @classmethod
        def param_space(cls):
            return {"fast": [5, 10, 20], "slow": [20, 50, 100]}

    The optimiser will instantiate the class with every combination::

        strategy = MyCrossStrategy(**params)
    """

    # ------------------------------------------------------------------
    # Required
    # ------------------------------------------------------------------

    @abstractmethod
    def on_bar(self, bar: "Bar", account: "AccountView") -> list["Order"]:
        """Called on every bar.  Return a list of Orders (may be empty)."""
        ...

    # ------------------------------------------------------------------
    # Optional lifecycle hooks
    # ------------------------------------------------------------------

    def on_start(self, context: BacktestContext) -> None:
        """Called once before the first bar.  Use for initialisation."""

    def on_end(self, context: BacktestContext) -> None:
        """Called once after the last bar.  Use for cleanup / logging."""

    def on_trade_closed(self, trade: "Trade") -> None:
        """Called immediately after any trade is settled."""

    # ------------------------------------------------------------------
    # Optional: parameter space declaration
    # ------------------------------------------------------------------

    @classmethod
    def param_space(cls) -> dict[str, list]:
        """Declare optimisable parameters and their candidate values.

        Returns an empty dict by default (= no automatic optimisation).

        Example::

            @classmethod
            def param_space(cls):
                return {
                    "fast_period":  [5, 10, 20],
                    "slow_period":  [20, 50, 100],
                    "threshold":    [0.01, 0.02],
                }
        """
        return {}

    # ------------------------------------------------------------------
    # Optional: scoring override
    # ------------------------------------------------------------------

    @classmethod
    def score(cls, result: "RunResult") -> float:  # type: ignore[name-defined]  # noqa: F821
        """Custom scoring function for parameter optimisation.

        By default the platform uses its built-in composite score.
        Override this to apply strategy-specific ranking logic.
        """
        raise NotImplementedError("Use default platform scorer")

    # ------------------------------------------------------------------
    # Helpers available inside on_bar()
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.__class__.__name__
