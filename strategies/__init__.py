"""
NEXUS AUTO SYSTEM - Strategy Package

Exports all strategy classes and the base strategy interface.

Usage:
    from strategies import (
        BaseStrategy, SignalDict,
        HarmonicFibStrategy,
        SMCStrategy,
        MeanReversionStrategy,
        BreakoutStrategy,
        LimitedGridStrategy,
    )

    # Instantiate a strategy
    strategy = SMCStrategy(name="smc", config_params={"swing_lookback": 10})

    # Or create with defaults
    strategy = MeanReversionStrategy()

    # Check requirements
    print(strategy.get_required_timeframes())
    print(strategy.get_required_indicators())

    # Run analysis
    candles = [...]  # list of candle dicts
    signal = strategy.on_candle(candles, "EURUSD", "H1")
    if signal:
        print(f"Signal: {signal['direction']} {signal['symbol']}")

All strategies conform to the BaseStrategy interface and produce
SignalDict objects compatible with the strategy_manager_agent's
event publishing pipeline.
"""

from .base_strategy import BaseStrategy, SignalDict
from .harmonic_fib_strategy import HarmonicFibStrategy
from .smc_strategy import SMCStrategy
from .mean_reversion_strategy import MeanReversionStrategy
from .breakout_strategy import BreakoutStrategy
from .limited_grid_strategy import LimitedGridStrategy


# ─── Strategy Registry ────────────────────────────────────────────
# Maps strategy names to their classes for dynamic loading.
# The strategy_manager_agent uses this for instantiation.

STRATEGY_REGISTRY: dict = {
    "harmonic_fib": HarmonicFibStrategy,
    "smc": SMCStrategy,
    "mean_reversion": MeanReversionStrategy,
    "breakout": BreakoutStrategy,
    "limited_grid": LimitedGridStrategy,
}


def get_strategy_names() -> list:
    """Return list of available strategy names."""
    return list(STRATEGY_REGISTRY.keys())


def create_strategy(
    name: str,
    config_params: dict = None,
) -> BaseStrategy:
    """
    Factory function to create a strategy instance by name.

    Args:
        name: Strategy name (key in STRATEGY_REGISTRY).
        config_params: Optional strategy-specific parameters.

    Returns:
        BaseStrategy subclass instance.

    Raises:
        ValueError: If strategy name is not found in registry.
    """
    if name not in STRATEGY_REGISTRY:
        available = ", ".join(STRATEGY_REGISTRY.keys())
        raise ValueError(
            f"Unknown strategy '{name}'. Available: {available}"
        )

    strategy_class = STRATEGY_REGISTRY[name]
    return strategy_class(name=name, config_params=config_params)


__all__ = [
    # Base
    "BaseStrategy",
    "SignalDict",
    # Strategies
    "HarmonicFibStrategy",
    "SMCStrategy",
    "MeanReversionStrategy",
    "BreakoutStrategy",
    "LimitedGridStrategy",
    # Utilities
    "STRATEGY_REGISTRY",
    "get_strategy_names",
    "create_strategy",
]
