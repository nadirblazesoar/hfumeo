# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Correlation Checker

Calculates and monitors price correlation between trading symbols.
Prevents over-concentration in correlated positions.

This is a service class used BY the RiskEngine — NOT a BaseAgent subclass.

Subscriptions:
    POSITION_OPENED -> update correlation state when new position opens

Uses:
    - DB market_data_cache for historical price data (primary)
    - MT5 live data as fallback
    - In-memory cache with 5-minute TTL to avoid repeated calculations
"""

import logging
import math
import threading
import time
from typing import Dict, List, Optional, Set, Tuple

from core.config import get_config
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager
from database.repositories import DatabaseManager

logger = logging.getLogger(__name__)

# Cache TTL: 5 minutes in seconds
_CORRELATION_CACHE_TTL = 300


class CorrelationChecker:
    """
    Monitors price correlation between symbols and enforces
    maximum correlated position limits.

    Uses a simplified Pearson correlation on recent close prices.
    Results are cached for 5 minutes to avoid repeated calculations.

    Usage::

        checker = CorrelationChecker()
        checker.initialize()
        ok, correlated = checker.check_new_position("EURUSD")
        if not ok:
            print(f"Too correlated with: {correlated}")
    """

    _instance: Optional["CorrelationChecker"] = None

    def __new__(cls) -> "CorrelationChecker":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._config = get_config()
        self._bus: EventBus = get_event_bus()
        self._state: SystemStateManager = get_state_manager()
        self._db: DatabaseManager = DatabaseManager()

        # Config values
        self._max_correlated_positions: int = self._config.risk.max_correlated_positions
        self._correlation_threshold: float = self._config.risk.correlation_threshold

        # Correlation matrix: (symbol_a, symbol_b) -> correlation value
        # Stored with normalized key pair (alphabetically sorted)
        self._correlation_matrix: Dict[Tuple[str, str], float] = {}

        # Cache tracking: (symbol_a, symbol_b) -> timestamp of calculation
        self._cache_timestamps: Dict[Tuple[str, str], float] = {}

        # Currently open position symbols
        self._open_symbols: Set[str] = set()

        # Thread safety
        self._lock = threading.RLock()

        # Default timeframe for correlation calculations
        self._timeframe: str = self._config.strategy.default_timeframe or "H1"

        # Number of candles to use for correlation
        self._lookback: int = 100

        logger.info(
            "CorrelationChecker initialized "
            "(max_correlated=%d, threshold=%.2f, timeframe=%s, lookback=%d)",
            self._max_correlated_positions,
            self._correlation_threshold,
            self._timeframe,
            self._lookback,
        )

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.POSITION_OPENED, self.handle_event)
        self._bus.subscribe(EventType.POSITION_CLOSED, self.handle_event)
        logger.info("CorrelationChecker subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.POSITION_OPENED, self.handle_event)
        self._bus.unsubscribe(EventType.POSITION_CLOSED, self.handle_event)
        logger.info("CorrelationChecker shut down")

    # ─── Core Methods ──────────────────────────────────────────────

    def calculate_correlation(self, symbol_a: str, symbol_b: str) -> float:
        """
        Calculate the Pearson correlation between two symbols based on
        recent close prices.

        Fetches last 100 candles from the DB cache (or MT5 as fallback),
        computes the Pearson correlation coefficient on the close price
        series.

        Results are cached for 5 minutes.

        Args:
            symbol_a: First trading symbol (e.g. "EURUSD").
            symbol_b: Second trading symbol (e.g. "GBPUSD").

        Returns:
            Pearson correlation coefficient (-1.0 to 1.0).
            Returns 0.0 if calculation fails.
        """
        if symbol_a == symbol_b:
            return 1.0

        key = self._make_key(symbol_a, symbol_b)

        with self._lock:
            # Check cache
            ts = self._cache_timestamps.get(key, 0)
            if time.time() - ts < _CORRELATION_CACHE_TTL:
                cached = self._correlation_matrix.get(key, 0.0)
                logger.debug(
                    "Correlation cache hit: %s-%s = %.4f",
                    symbol_a, symbol_b, cached,
                )
                return cached

        # Not in cache or expired — calculate
        correlation = self._compute_correlation(symbol_a, symbol_b)

        with self._lock:
            self._correlation_matrix[key] = correlation
            self._cache_timestamps[key] = time.time()

        logger.debug(
            "Correlation calculated: %s-%s = %.4f",
            symbol_a, symbol_b, correlation,
        )
        return correlation

    def check_new_position(self, symbol: str) -> Tuple[bool, List[str]]:
        """
        Check if adding a new position in the given symbol would
        exceed the maximum allowed correlated positions.

        Compares the new symbol against all currently open position
        symbols. If the number of correlated symbols already at or
        above the threshold would be exceeded, the position is rejected.

        Args:
            symbol: The symbol being considered for a new position.

        Returns:
            Tuple of (allowed, list_of_correlated_symbols).
            - allowed: True if the new position does not violate
                      correlation limits.
            - correlated_symbols: List of open symbols that are
              correlated with the new symbol above the threshold.
        """
        with self._lock:
            open_symbols = set(self._open_symbols)

        # Remove the symbol itself if already present (e.g., adding to existing)
        open_symbols.discard(symbol)

        if not open_symbols:
            return True, []

        correlated_symbols: List[str] = []

        for open_symbol in open_symbols:
            try:
                corr = self.calculate_correlation(symbol, open_symbol)
                # Check absolute correlation (both high positive and high negative)
                if abs(corr) >= self._correlation_threshold:
                    correlated_symbols.append(open_symbol)
            except Exception as e:
                logger.warning(
                    "Failed to check correlation %s-%s: %s",
                    symbol, open_symbol, e,
                )
                # On error, assume no correlation (permissive)
                continue

        # Check if adding this would exceed the limit
        if len(correlated_symbols) >= self._max_correlated_positions:
            logger.warning(
                "Correlation check REJECTED for %s: "
                "%d correlated positions (%s), max=%d",
                symbol, len(correlated_symbols),
                correlated_symbols, self._max_correlated_positions,
            )
            return False, correlated_symbols

        logger.debug(
            "Correlation check APPROVED for %s: "
            "%d correlated positions (max=%d)",
            symbol, len(correlated_symbols),
            self._max_correlated_positions,
        )
        return True, correlated_symbols

    def get_correlated_groups(self) -> List[Set[str]]:
        """
        Identify groups of currently open symbols that are correlated
        with each other above the threshold.

        Uses a simple union-find approach: two symbols are in the same
        group if their correlation exceeds the threshold.

        Returns:
            List of sets, where each set contains mutually correlated
            symbols. Only groups with 2+ members are returned.
        """
        with self._lock:
            open_symbols = set(self._open_symbols)

        if len(open_symbols) < 2:
            return []

        symbol_list = sorted(open_symbols)

        # Build adjacency: symbol -> set of symbols correlated with it
        adjacency: Dict[str, Set[str]] = {s: set() for s in symbol_list}

        for i in range(len(symbol_list)):
            for j in range(i + 1, len(symbol_list)):
                s_a = symbol_list[i]
                s_b = symbol_list[j]
                try:
                    corr = self.calculate_correlation(s_a, s_b)
                    if abs(corr) >= self._correlation_threshold:
                        adjacency[s_a].add(s_b)
                        adjacency[s_b].add(s_a)
                except Exception:
                    continue

        # Find connected components using BFS
        visited: Set[str] = set()
        groups: List[Set[str]] = []

        for symbol in symbol_list:
            if symbol in visited:
                continue

            # BFS
            group: Set[str] = set()
            queue = [symbol]

            while queue:
                current = queue.pop(0)
                if current in visited:
                    continue
                visited.add(current)
                group.add(current)
                queue.extend(adjacency[current] - visited)

            if len(group) >= 2:
                groups.append(group)

        return groups

    def update_correlation_matrix(self) -> None:
        """
        Force-refresh the correlation matrix for all currently open
        symbols. Clears the cache and recalculates all pairs.
        """
        with self._lock:
            open_symbols = set(self._open_symbols)
            self._cache_timestamps.clear()
            self._correlation_matrix.clear()

        if len(open_symbols) < 2:
            return

        symbol_list = sorted(open_symbols)
        pairs = len(symbol_list) * (len(symbol_list) - 1) // 2
        logger.info(
            "Refreshing correlation matrix for %d symbols (%d pairs)",
            len(symbol_list), pairs,
        )

        for i in range(len(symbol_list)):
            for j in range(i + 1, len(symbol_list)):
                try:
                    self.calculate_correlation(symbol_list[i], symbol_list[j])
                except Exception as e:
                    logger.warning(
                        "Failed to refresh %s-%s: %s",
                        symbol_list[i], symbol_list[j], e,
                    )

        logger.info("Correlation matrix refresh complete")

    # ─── Properties ─────────────────────────────────────────────────

    @property
    def open_symbols(self) -> Set[str]:
        """Return a copy of the currently tracked open position symbols."""
        with self._lock:
            return set(self._open_symbols)

    @property
    def max_correlated_positions(self) -> int:
        """Return the configured maximum correlated positions."""
        return self._max_correlated_positions

    @property
    def correlation_threshold(self) -> float:
        """Return the configured correlation threshold."""
        return self._correlation_threshold

    # ─── Event Handler ──────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        POSITION_OPENED: Add symbol to tracked set, update correlation.
        POSITION_CLOSED: Remove symbol from tracked set.
        """
        try:
            if event.type == EventType.POSITION_OPENED:
                symbol = event.data.get("symbol", "")
                if symbol:
                    with self._lock:
                        self._open_symbols.add(symbol)
                    logger.debug(
                        "CorrelationChecker: added open symbol %s (%d total)",
                        symbol, len(self._open_symbols),
                    )

            elif event.type == EventType.POSITION_CLOSED:
                symbol = event.data.get("symbol", "")
                if symbol:
                    with self._lock:
                        # Only remove if no other positions for this symbol
                        self._open_symbols.discard(symbol)
                    logger.debug(
                        "CorrelationChecker: removed closed symbol %s (%d total)",
                        symbol, len(self._open_symbols),
                    )

        except Exception as e:
            logger.error("CorrelationChecker event handler error: %s", e)

    # ─── Private Helpers ────────────────────────────────────────────

    @staticmethod
    def _make_key(symbol_a: str, symbol_b: str) -> Tuple[str, str]:
        """
        Create a normalized key pair (alphabetically sorted) for
        consistent cache lookups.
        """
        return tuple(sorted([symbol_a, symbol_b]))  # type: ignore[return-value]

    def _compute_correlation(self, symbol_a: str, symbol_b: str) -> float:
        """
        Compute Pearson correlation between two symbols.

        Tries to fetch close prices from the DB cache first.
        Falls back to MT5 if DB data is unavailable.

        Returns:
            Pearson correlation coefficient (-1.0 to 1.0), or 0.0 on failure.
        """
        prices_a = self._fetch_prices(symbol_a)
        prices_b = self._fetch_prices(symbol_b)

        if not prices_a or not prices_b:
            logger.warning(
                "Cannot compute correlation %s-%s: insufficient price data "
                "(a=%d, b=%d candles)",
                symbol_a, symbol_b, len(prices_a), len(prices_b),
            )
            return 0.0

        # Align series to the shorter length
        n = min(len(prices_a), len(prices_b))
        if n < 20:
            logger.warning(
                "Not enough overlapping data for %s-%s: %d points",
                symbol_a, symbol_b, n,
            )
            return 0.0

        prices_a = prices_a[-n:]
        prices_b = prices_b[-n:]

        return self._pearson_correlation(prices_a, prices_b)

    def _fetch_prices(self, symbol: str) -> List[float]:
        """
        Fetch recent close prices for a symbol.

        Tries DB cache first, then falls back to MT5.

        Returns:
            List of close prices (most recent last).
        """
        prices: List[float] = []

        # Try DB cache first
        try:
            candles = self._db.get_cached_candles(
                symbol=symbol,
                timeframe=self._timeframe,
                limit=self._lookback,
            )
            if candles:
                # Records come in DESC order from the DB query — reverse them
                prices = [c.close for c in reversed(candles)]
                if len(prices) >= 20:
                    logger.debug(
                        "Fetched %d candles for %s from DB cache",
                        len(prices), symbol,
                    )
                    return prices
        except Exception as e:
            logger.debug(
                "DB cache fetch failed for %s: %s", symbol, e,
            )

        # Fallback: try MT5 via connector
        try:
            from trading.broker.mt5_connector import get_mt5_connector
            mt5 = get_mt5_connector()
            if mt5.is_connected():
                candles = mt5.get_candles(
                    symbol=symbol,
                    timeframe=self._timeframe,
                    count=self._lookback,
                )
                if candles:
                    prices = [c["close"] for c in candles]
                    logger.debug(
                        "Fetched %d candles for %s from MT5 connector",
                        len(prices), symbol,
                    )
        except Exception as e:
            logger.debug("MT5 connector fetch failed for %s: %s", symbol, e)

        return prices

    @staticmethod
    def _pearson_correlation(x: List[float], y: List[float]) -> float:
        """
        Calculate the Pearson correlation coefficient between two
        equal-length lists of floats.

        Args:
            x: First data series.
            y: Second data series (must be same length as x).

        Returns:
            Correlation coefficient in range [-1.0, 1.0].
            Returns 0.0 on error (e.g., zero variance).
        """
        n = len(x)
        if n != len(y) or n < 2:
            return 0.0

        # Calculate means
        mean_x = sum(x) / n
        mean_y = sum(y) / n

        # Calculate covariance and variances
        cov_xy = 0.0
        var_x = 0.0
        var_y = 0.0

        for i in range(n):
            dx = x[i] - mean_x
            dy = y[i] - mean_y
            cov_xy += dx * dy
            var_x += dx * dx
            var_y += dy * dy

        # Check for zero variance
        if var_x == 0.0 or var_y == 0.0:
            return 0.0

        correlation = cov_xy / math.sqrt(var_x * var_y)
        # Clamp to [-1, 1] to handle floating point errors
        return max(-1.0, min(1.0, round(correlation, 6)))

    # ─── Status ─────────────────────────────────────────────────────

    def get_status(self) -> dict:
        """Return a status dict for dashboard/reporting."""
        with self._lock:
            # Count cached entries
            cache_size = len(self._correlation_matrix)
            # Count stale entries
            now = time.time()
            stale = sum(
                1 for ts in self._cache_timestamps.values()
                if now - ts >= _CORRELATION_CACHE_TTL
            )

            return {
                "open_symbols": sorted(self._open_symbols),
                "open_symbol_count": len(self._open_symbols),
                "max_correlated_positions": self._max_correlated_positions,
                "correlation_threshold": self._correlation_threshold,
                "cached_pairs": cache_size,
                "stale_pairs": stale,
                "correlated_groups": [
                    sorted(g) for g in self.get_correlated_groups()
                ],
            }


# ─── Global singleton accessor ────────────────────────────────────
def get_correlation_checker() -> CorrelationChecker:
    return CorrelationChecker()
