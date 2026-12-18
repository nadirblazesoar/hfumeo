# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Strategy Manager Agent

Strategy lifecycle manager. Loads, enables, disables, and runs trading
strategies. When a strategy produces a signal, it publishes a
SIGNAL_GENERATED event via the event bus — the RiskAgent picks it up.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.

Key Flow:
    MARKET_CANDLE event -> StrategyManagerAgent processes candle ->
    strategy.on_candle() -> signal produced ->
    SIGNAL_GENERATED published -> RiskAgent handles it
"""

import importlib
import logging
import time
from typing import Any, Dict, List, Optional, Type

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


# Strategy module path prefix
_STRATEGY_MODULE_PREFIX = "strategies"


class StrategyManagerAgent(BaseAgent):
    """
    Strategy lifecycle manager agent.

    Responsibilities:
    - Load enabled strategies from config on startup
    - Subscribe to MARKET_CANDLE events
    - Pass candle data to active strategies for evaluation
    - When a strategy produces a signal, publish SIGNAL_GENERATED via event bus
    - Provide enable_strategy() / disable_strategy() for runtime control
    - Track strategy instances and their state

    IMPORTANT: Strategy generates signal -> publishes event ->
    RiskAgent picks it up (not direct call).
    """

    def __init__(self):
        super().__init__(name="strategy_manager", tick_interval=10.0)

        # Active strategy instances: name -> instance
        self._strategies: Dict[str, Any] = {}

        # Strategy config: name -> config dict (from YAML or defaults)
        self._strategy_configs: Dict[str, Dict[str, Any]] = {}

        # Track which strategies are enabled
        self._enabled_strategies: set = set()

        # Per-strategy last evaluation time (to avoid redundant evals)
        self._last_eval_time: Dict[str, float] = {}
        self._min_eval_interval: float = 2.0  # seconds between evals per strategy

        # Stats
        self._signals_generated: int = 0
        self._evaluations_run: int = 0
        self._errors: int = 0

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Load enabled strategies from config, subscribe to MARKET_CANDLE events."""
        self._event_bus.subscribe(EventType.MARKET_CANDLE, self.handle_event)

        # Load strategies configured in config
        enabled_names = list(self._config.strategy.enabled_strategies)

        if not enabled_names:
            self._logger.info(
                "No strategies configured in enabled_strategies — "
                "available: smc_strategy, breakout_strategy, "
                "mean_reversion_strategy, harmonic_fib_strategy, "
                "limited_grid_strategy"
            )
            return

        for name in enabled_names:
            try:
                self.load_strategy(name)
                self.enable_strategy(name)
            except Exception as e:
                self._errors += 1
                self._logger.error("Failed to load strategy '%s': %s", name, e)
                self._state_manager.record_error(
                    "strategy_manager", f"Failed to load {name}: {e}"
                )

        # Update state manager with active strategies
        self._state_manager.set_active_strategies(list(self._enabled_strategies))

        self._logger.info(
            "StrategyManagerAgent started — loaded=%d enabled=%d",
            len(self._strategies), len(self._enabled_strategies),
        )

    def on_stop(self) -> None:
        """Disable all strategies and unsubscribe."""
        for name in list(self._enabled_strategies):
            try:
                self.disable_strategy(name)
            except Exception:
                pass

        self._event_bus.unsubscribe(EventType.MARKET_CANDLE, self.handle_event)

        self._logger.info(
            "StrategyManagerAgent stopped — signals=%d evals=%d errors=%d",
            self._signals_generated, self._evaluations_run, self._errors,
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic tick every 10 seconds.
        Run active strategies on their latest cached data.
        This is a fallback evaluation in case MARKET_CANDLE events
        are sparse — strategies should primarily be driven by events.
        """
        now = time.time()
        for name in list(self._enabled_strategies):
            strategy = self._strategies.get(name)
            if strategy is None:
                continue

            # Respect minimum eval interval
            last = self._last_eval_time.get(name, 0.0)
            if now - last < self._min_eval_interval:
                continue

            try:
                # Some strategies have an evaluate() or on_tick() method
                if hasattr(strategy, "evaluate"):
                    signal = strategy.evaluate()
                    if signal:
                        self._handle_strategy_signal(name, signal)
                elif hasattr(strategy, "on_tick"):
                    strategy.on_tick()

                self._last_eval_time[name] = now
                self._evaluations_run += 1
            except Exception as e:
                self._errors += 1
                self._logger.error(
                    "Strategy '%s' tick evaluation error: %s", name, e
                )

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Handle MARKET_CANDLE events.
        Pass candle data to all active strategies for signal evaluation.
        """
        try:
            if event.type == EventType.MARKET_CANDLE:
                self._on_market_candle(event)
        except Exception as e:
            self._logger.error(
                "StrategyManagerAgent event handler error: %s", e
            )

    def _on_market_candle(self, event: Event) -> None:
        """
        Process a MARKET_CANDLE event by passing it to all active strategies.

        Each strategy that has an on_candle() method receives the candle data.
        If the strategy returns a signal dict, publish SIGNAL_GENERATED.
        """
        data = event.data
        symbol = data.get("symbol", "")
        timeframe = data.get("timeframe", "")

        now = time.time()

        for name in list(self._enabled_strategies):
            strategy = self._strategies.get(name)
            if strategy is None:
                continue

            # Check if strategy trades this symbol/timeframe
            if hasattr(strategy, "symbols") and symbol not in strategy.symbols:
                continue
            if hasattr(strategy, "timeframe") and timeframe != strategy.timeframe:
                continue

            # Respect minimum eval interval
            key = f"{name}:{symbol}:{timeframe}"
            last = self._last_eval_time.get(key, 0.0)
            if now - last < self._min_eval_interval:
                continue

            try:
                # Pass candle to strategy
                if hasattr(strategy, "on_candle"):
                    signal = strategy.on_candle(data)
                    if signal:
                        self._handle_strategy_signal(name, signal)

                self._last_eval_time[key] = now
                self._evaluations_run += 1

            except Exception as e:
                self._errors += 1
                self._logger.error(
                    "Strategy '%s' error on candle %s %s: %s",
                    name, symbol, timeframe, e,
                )
                self._event_bus.publish_simple(
                    EventType.STRATEGY_ERROR,
                    data={
                        "strategy": name,
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "error": str(e),
                    },
                    source="strategy_manager_agent",
                )

    # ─── Signal Handling ───────────────────────────────────────────

    def _handle_strategy_signal(self, strategy_name: str, signal: Dict[str, Any]) -> None:
        """
        Process a signal produced by a strategy.

        Enriches the signal with metadata and publishes SIGNAL_GENERATED
        via the event bus. The RiskAgent will pick this up and run
        risk checks — no direct call.

        Args:
            strategy_name: Name of the strategy that produced the signal.
            signal: Signal dict with at least: symbol, direction, entry, sl, tp.
                    Optional: timeframe, confidence, metadata.
        """
        # Validate minimum required fields
        required = ["symbol", "direction"]
        for field in required:
            if field not in signal or not signal[field]:
                self._logger.warning(
                    "Strategy '%s' produced invalid signal (missing %s): %s",
                    strategy_name, field, signal,
                )
                return

        # Build enriched signal data
        signal_data = {
            "symbol": signal.get("symbol", ""),
            "direction": signal.get("direction", "").upper(),
            "entry": signal.get("entry") or signal.get("entry_price"),
            "sl": signal.get("sl") or signal.get("stop_loss"),
            "tp": signal.get("tp") or signal.get("take_profit"),
            "strategy": strategy_name,
            "timeframe": signal.get("timeframe", self._config.strategy.default_timeframe),
            "confidence": float(signal.get("confidence", 0.5)),
            "metadata": signal.get("metadata", {}),
            "signal_id": signal.get("signal_id"),
            "source": "strategy_manager_agent",
        }

        # Publish SIGNAL_GENERATED event — RiskAgent will handle it
        self._event_bus.publish_simple(
            EventType.SIGNAL_GENERATED,
            data=signal_data,
            source="strategy_manager_agent",
        )

        self._signals_generated += 1
        self._logger.info(
            "Signal from '%s': %s %s entry=%.5f sl=%.5f tp=%.5f conf=%.2f",
            strategy_name,
            signal_data["direction"],
            signal_data["symbol"],
            signal_data["entry"] or 0.0,
            signal_data["sl"] or 0.0,
            signal_data["tp"] or 0.0,
            signal_data["confidence"],
        )

    # ─── Strategy Lifecycle ────────────────────────────────────────

    def load_strategy(self, strategy_name: str) -> Any:
        """
        Dynamically import and instantiate a strategy from the strategies/ module.

        Args:
            strategy_name: Name of the strategy (e.g. "smc_strategy").

        Returns:
            The strategy instance.

        Raises:
            ImportError: If the module cannot be imported.
            AttributeError: If the class cannot be found.
            Exception: If instantiation fails.
        """
        if strategy_name in self._strategies:
            self._logger.debug("Strategy '%s' already loaded", strategy_name)
            return self._strategies[strategy_name]

        # Convert name to module path: "smc_strategy" -> "strategies.smc_strategy"
        module_path = f"{_STRATEGY_MODULE_PREFIX}.{strategy_name}"

        # Import the module
        module = importlib.import_module(module_path)

        # Find the strategy class
        # Convention: class name is CamelCase of snake_case name
        class_name = self._to_camel_case(strategy_name)
        strategy_class = getattr(module, class_name, None)

        if strategy_class is None:
            # Try alternate naming: e.g., SMCStrategy for smc_strategy
            parts = strategy_name.replace("_strategy", "").split("_")
            class_name = "".join(p.capitalize() for p in parts) + "Strategy"
            strategy_class = getattr(module, class_name, None)

        if strategy_class is None:
            raise AttributeError(
                f"Cannot find strategy class in {module_path} "
                f"(tried: {_to_camel_case(strategy_name)}, {class_name})"
            )

        # Instantiate with config
        try:
            instance = strategy_class(config=self._config)
        except TypeError:
            # Strategy doesn't accept config in constructor
            instance = strategy_class()

        self._strategies[strategy_name] = instance
        self._logger.info("Loaded strategy: %s (class=%s)", strategy_name, class_name)
        return instance

    def enable_strategy(self, name: str) -> bool:
        """
        Enable a loaded strategy.

        Args:
            name: Strategy name.

        Returns:
            True if successfully enabled.
        """
        if name not in self._strategies:
            self._logger.warning("Cannot enable '%s': not loaded", name)
            return False

        self._enabled_strategies.add(name)

        # Update state manager
        self._state_manager.set_active_strategies(list(self._enabled_strategies))

        # Publish strategy enabled event
        strategy = self._strategies[name]
        symbols = getattr(strategy, "symbols", self._config.strategy.symbols)
        self._event_bus.publish_simple(
            EventType.STRATEGY_ENABLED,
            data={
                "strategy": name,
                "symbols": list(symbols) if symbols else [],
            },
            source="strategy_manager_agent",
        )

        self._logger.info("Strategy enabled: %s", name)
        return True

    def disable_strategy(self, name: str) -> bool:
        """
        Disable an active strategy.

        Args:
            name: Strategy name.

        Returns:
            True if successfully disabled.
        """
        if name not in self._enabled_strategies:
            self._logger.debug("Strategy '%s' is not enabled", name)
            return False

        self._enabled_strategies.discard(name)

        # Update state manager
        self._state_manager.set_active_strategies(list(self._enabled_strategies))

        # Publish strategy disabled event
        self._event_bus.publish_simple(
            EventType.STRATEGY_DISABLED,
            data={"strategy": name},
            source="strategy_manager_agent",
        )

        self._logger.info("Strategy disabled: %s", name)
        return True

    # ─── Public API ────────────────────────────────────────────────

    def get_active_strategies(self) -> List[Dict[str, Any]]:
        """
        Return list of active (enabled) strategy instances.

        Returns:
            List of dicts with: name, class_name, symbols, timeframe.
        """
        result = []
        for name in self._enabled_strategies:
            strategy = self._strategies.get(name)
            if strategy:
                result.append({
                    "name": name,
                    "class_name": type(strategy).__name__,
                    "symbols": getattr(strategy, "symbols", []),
                    "timeframe": getattr(strategy, "timeframe", ""),
                })
        return result

    def get_status(self) -> Dict[str, Any]:
        """
        Return strategy manager status.

        Returns:
            Dict with loaded, enabled, signals_generated, evaluations_run, errors.
        """
        return {
            "loaded_strategies": list(self._strategies.keys()),
            "enabled_strategies": list(self._enabled_strategies),
            "signals_generated": self._signals_generated,
            "evaluations_run": self._evaluations_run,
            "errors": self._errors,
            "active_details": self.get_active_strategies(),
        }

    # ─── Helpers ───────────────────────────────────────────────────

    @staticmethod
    def _to_camel_case(snake_str: str) -> str:
        """Convert snake_case to CamelCase."""
        return "".join(p.capitalize() for p in snake_str.split("_"))


def _to_camel_case(snake_str: str) -> str:
    """Module-level helper for load_strategy."""
    return StrategyManagerAgent._to_camel_case(snake_str)
