# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Market Intelligence Agent

Market data and analysis coordinator. Responsible for fetching candle
data from MT5, processing tick updates, and publishing MARKET_CANDLE
events that other agents (e.g., StrategyManagerAgent) consume.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class MarketIntelligenceAgent(BaseAgent):
    """
    Market data and analysis coordinator agent.

    Responsibilities:
    - Subscribe to MARKET_TICK events for real-time tick processing
    - On each tick, fetch latest candles for active symbols
    - Publish MARKET_CANDLE events with OHLCV data
    - Track last-fetched candle timestamps per symbol to avoid duplicates
    - Provide get_market_overview() for dashboard/API consumption

    Uses trading engine services (MT5 connector via data_manager)
    and market/ modules for data fetching.
    """

    def __init__(self):
        super().__init__(name="market_intelligence", tick_interval=5.0)

        # Active symbols from config
        self._symbols: List[str] = []
        self._default_timeframe: str = "H1"
        self._candle_count: int = 100

        # Track last published candle time per symbol+timeframe
        # to avoid publishing duplicate candle events
        self._last_candle_time: Dict[str, float] = {}

        # Latest tick data per symbol
        self._latest_ticks: Dict[str, Dict[str, Any]] = {}

        # Data manager reference (lazy loaded)
        self._data_manager: Optional[Any] = None
        self._mt5_connector: Optional[Any] = None

        # Stats
        self._candles_published: int = 0
        self._ticks_processed: int = 0
        self._fetch_errors: int = 0

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Subscribe to MARKET_TICK events, load symbols from config, init data sources."""
        self._event_bus.subscribe(EventType.MARKET_TICK, self.handle_event)

        # Load symbols from config
        self._symbols = list(self._config.strategy.symbols)
        self._default_timeframe = self._config.strategy.default_timeframe

        # Register active symbols in state manager
        for symbol in self._symbols:
            self._state_manager.add_active_symbol(symbol)

        # Initialize MT5 connector for data fetching
        self._init_data_sources()

        self._logger.info(
            "MarketIntelligenceAgent started — symbols=%s timeframe=%s",
            self._symbols, self._default_timeframe,
        )

    def on_stop(self) -> None:
        """Unsubscribe from events and clean up data sources."""
        self._event_bus.unsubscribe(EventType.MARKET_TICK, self.handle_event)
        self._logger.info(
            "MarketIntelligenceAgent stopped — candles_published=%d ticks=%d errors=%d",
            self._candles_published, self._ticks_processed, self._fetch_errors,
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic fetch every 5 seconds.
        For each active symbol, fetch latest candles and publish
        MARKET_CANDLE events for new data.
        """
        for symbol in self._symbols:
            try:
                candles = self.fetch_market_data(
                    symbol=symbol,
                    timeframe=self._default_timeframe,
                    count=1,  # Only get the latest candle
                )
                if candles:
                    latest = candles[-1]
                    self._publish_candle_if_new(symbol, self._default_timeframe, latest)
            except Exception as e:
                self._fetch_errors += 1
                self._logger.debug(
                    "Tick fetch error for %s: %s", symbol, e
                )

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Handle MARKET_TICK events.
        Processes tick data, updates latest tick cache, and publishes
        a candle update if the tick represents a new candle.
        """
        try:
            if event.type == EventType.MARKET_TICK:
                self._on_market_tick(event)
        except Exception as e:
            self._logger.error("MarketIntelligenceAgent event handler error: %s", e)

    def _on_market_tick(self, event: Event) -> None:
        """Process incoming tick data."""
        data = event.data
        symbol = data.get("symbol", "")
        if not symbol:
            return

        self._ticks_processed += 1

        # Store latest tick
        self._latest_ticks[symbol] = {
            "bid": data.get("bid", 0.0),
            "ask": data.get("ask", 0.0),
            "last": data.get("last", 0.0),
            "volume": data.get("volume", 0),
            "time": data.get("time", time.time()),
            "timestamp": time.time(),
        }

        self._logger.debug(
            "Tick processed: %s bid=%.5f ask=%.5f",
            symbol,
            data.get("bid", 0.0),
            data.get("ask", 0.0),
        )

    # ─── Data Fetching ─────────────────────────────────────────────

    def fetch_market_data(
        self,
        symbol: str,
        timeframe: str = "H1",
        count: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Fetch candle data for a symbol from MT5.

        Args:
            symbol:   Trading symbol (e.g. "EURUSD").
            timeframe: Chart timeframe string (e.g. "H1", "M15").
            count:    Number of candles to fetch.

        Returns:
            List of candle dicts with keys: time, open, high, low, close, volume, tick_volume.
            Empty list if fetch fails.
        """
        try:
            # Try MT5 connector directly
            if self._mt5_connector and self._mt5_connector.is_connected():
                mt5_timeframe = self._map_timeframe(timeframe)
                if mt5_timeframe is not None:
                    import MetaTrader5 as mt5_lib
                    rates = mt5_lib.copy_rates_from_pos(
                        symbol, mt5_timeframe, 0, count,
                    )
                    if rates is not None and len(rates) > 0:
                        candles = []
                        for row in rates:
                            candles.append({
                                "time": row[0],
                                "open": float(row[1]),
                                "high": float(row[2]),
                                "low": float(row[3]),
                                "close": float(row[4]),
                                "tick_volume": int(row[5]),
                                "volume": int(row[5]),
                                "spread": int(row[6]) if len(row) > 6 else 0,
                            })
                        return candles

            # Try data_manager if available
            if self._data_manager is not None:
                candles = self._data_manager.get_candles(symbol, timeframe, count)
                if candles:
                    return candles

            self._fetch_errors += 1
            self._logger.debug(
                "No data source available for %s %s", symbol, timeframe
            )
            return []

        except ImportError:
            self._logger.debug("MetaTrader5 module not available")
            return []
        except Exception as e:
            self._fetch_errors += 1
            self._logger.error(
                "Failed to fetch market data for %s %s: %s",
                symbol, timeframe, e,
            )
            return []

    # ─── Candle Publishing ─────────────────────────────────────────

    def _publish_candle_if_new(
        self,
        symbol: str,
        timeframe: str,
        candle: Dict[str, Any],
    ) -> None:
        """
        Publish a MARKET_CANDLE event if this candle is newer than
        the last published one for this symbol+timeframe.
        """
        key = f"{symbol}:{timeframe}"
        candle_time = candle.get("time", 0)

        # Check if this is a new candle
        if key in self._last_candle_time and candle_time <= self._last_candle_time[key]:
            return  # Duplicate or older candle

        self._last_candle_time[key] = candle_time
        self._candles_published += 1

        candle_event_data = {
            "symbol": symbol,
            "timeframe": timeframe,
            "time": candle_time,
            "open": candle.get("open", 0.0),
            "high": candle.get("high", 0.0),
            "low": candle.get("low", 0.0),
            "close": candle.get("close", 0.0),
            "volume": candle.get("volume", 0) or candle.get("tick_volume", 0),
            "spread": candle.get("spread", 0),
            "is_new_candle": True,
        }

        self._event_bus.publish_simple(
            EventType.MARKET_CANDLE,
            data=candle_event_data,
            source="market_intelligence_agent",
        )

        self._logger.debug(
            "Candle published: %s %s O=%.5f H=%.5f L=%.5f C=%.5f",
            symbol, timeframe,
            candle.get("open", 0.0),
            candle.get("high", 0.0),
            candle.get("low", 0.0),
            candle.get("close", 0.0),
        )

    # ─── Initialization Helpers ────────────────────────────────────

    def _init_data_sources(self) -> None:
        """Initialize MT5 connector and data_manager references."""
        try:
            from trading.broker.mt5_connector import get_mt5_connector
            self._mt5_connector = get_mt5_connector()
        except Exception as e:
            self._logger.warning("Could not init MT5 connector: %s", e)

        try:
            from market.data_manager import DataManager
            self._data_manager = DataManager()
        except Exception as e:
            self._logger.debug("Could not init DataManager: %s", e)

    @staticmethod
    def _map_timeframe(timeframe: str) -> Optional[Any]:
        """
        Map a timeframe string to MetaTrader5 timeframe constant.

        Returns:
            MT5 timeframe constant, or None if not mappable.
        """
        try:
            import MetaTrader5 as mt5_lib
            mapping = {
                "M1": mt5_lib.TIMEFRAME_M1,
                "M5": mt5_lib.TIMEFRAME_M5,
                "M15": mt5_lib.TIMEFRAME_M15,
                "M30": mt5_lib.TIMEFRAME_M30,
                "H1": mt5_lib.TIMEFRAME_H1,
                "H4": mt5_lib.TIMEFRAME_H4,
                "D1": mt5_lib.TIMEFRAME_D1,
                "W1": mt5_lib.TIMEFRAME_W1,
                "MN1": mt5_lib.TIMEFRAME_MN1,
            }
            return mapping.get(timeframe)
        except ImportError:
            return None

    # ─── Public API ────────────────────────────────────────────────

    def get_market_overview(self) -> Dict[str, Any]:
        """
        Return a market overview dict with all symbols' current status.

        Returns:
            Dict with:
                - symbols: list of tracked symbols
                - latest_ticks: per-symbol latest tick data
                - candles_published: total candles published
                - ticks_processed: total ticks processed
                - fetch_errors: total fetch errors
                - default_timeframe: configured default timeframe
        """
        return {
            "symbols": self._symbols,
            "latest_ticks": dict(self._latest_ticks),
            "candles_published": self._candles_published,
            "ticks_processed": self._ticks_processed,
            "fetch_errors": self._fetch_errors,
            "default_timeframe": self._default_timeframe,
            "data_sources": {
                "mt5_connected": (
                    self._mt5_connector.is_connected()
                    if self._mt5_connector else False
                ),
                "data_manager_available": self._data_manager is not None,
            },
        }
