"""StrategyRegistry — global registry for named strategies.

Allows any module to register a Strategy class by name and retrieve it later.
Used by the unified CLI, the optimizer, and tests.

Usage
-----
Registration (in strategy file):
::

    from backend.backtest.core.registry import StrategyRegistry

    @StrategyRegistry.register("MACross")
    class MACrossStrategy(Strategy):
        ...

Or programmatic registration:
::

    StrategyRegistry.register("MyStrat")(MyStrategy)

Retrieval:
::

    cls = StrategyRegistry.get("MACross")         # raises KeyError if missing
    cls = StrategyRegistry.get("MACross", None)   # returns None if missing
    all_names = StrategyRegistry.list_names()
"""
from __future__ import annotations

from typing import Type, TYPE_CHECKING

if TYPE_CHECKING:
    from .strategy import Strategy


class StrategyRegistry:
    """Global name → Strategy class mapping."""

    _registry: dict[str, Type] = {}

    @classmethod
    def register(cls, name: str):
        """Decorator or function to register a strategy class under *name*."""
        def _decorator(strategy_cls):
            cls._registry[name] = strategy_cls
            return strategy_cls
        return _decorator

    @classmethod
    def get(cls, name: str, default=...) -> Type:
        """Return the Strategy class registered under *name*.

        Raises KeyError if the name is not registered and no default given.
        """
        if name in cls._registry:
            return cls._registry[name]
        if default is not ...:
            return default
        available = ", ".join(sorted(cls._registry)) or "(none)"
        raise KeyError(
            f"Strategy {name!r} not registered. Available: {available}"
        )

    @classmethod
    def list_names(cls) -> list[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def register_all_from_module(cls, module_or_path: str) -> None:
        """Import a module so its @register decorators run."""
        import importlib
        importlib.import_module(module_or_path)


# ---------------------------------------------------------------------------
# Auto-register built-in strategies on import of this module
# ---------------------------------------------------------------------------

def _auto_register():
    try:
        from backend.backtest.strategies.examples.ma_cross import MACrossStrategy
        StrategyRegistry.register("MACross")(MACrossStrategy)
    except Exception:
        pass
    try:
        from backend.backtest.strategies.amplitude_strategy import AmplitudeStrategy
        StrategyRegistry.register("Amplitude")(AmplitudeStrategy)
    except Exception:
        pass


_auto_register()
