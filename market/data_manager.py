# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Data Manager

Manages candle data: fetching from MT5, caching to SQLite,
gap detection/filling, and multi-timeframe data retrieval.
Implements the Singleton pattern.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from database.repositories import DatabaseManager
from trading.broker.mt5_connector import MT5Connector, get_mt5_connector

logger = logging.getLogger(__name__)


# ─── Timeframe mapping to minutes ──────────────────────────────

TIMEFRAME_MINUTES: Dict[str, int] = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
    "W1": 10080,
    "MN1": 43200,
}


# ─── Session detection thresholds (UTC hours) ──────────────────

_SESSION_WINDOWS = [
    ("Asian", 0, 9),
    ("London", 7, 16),
    ("New York", 12, 21),
    ("Overlap", 12, 16),  # London + NY overlap
]


class DataManager:
    """
    Centralised candle-data manager for NEXUS AUTO SYSTEM.

    Responsibilities:
    - Fetch candles from MT5 (or fallback to DB cache)
    - Persist candles to SQLite for offline use
    - Detect and flag gaps in cached data
    - Provide spread and session helpers

    Singleton — use :func:`get_data_manager` to obtain the instance.
    """

    _instance: Optional["DataManager"] = None

    def __new__(cls) -> "DataManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._mt5: MT5Connector = get_mt5_connector()
        self._db: DatabaseManager = DatabaseManager()
        self._in_memory_cache: Dict[str, List[Dict]] = {}
        logger.info("DataManager initialized")

    # ─── Candle Retrieval ───────────────────────────────────────

    def get_candles(
        self,
        symbol: str,
        timeframe: str = "H1",
        count: int = 100,
    ) -> List[Dict]:
        """
        Get candles for *symbol* / *timeframe*.

        Priority:
        1. Fetch fresh from MT5 if connected
        2. Fall back to DB cache
        3. Return empty list

        Candles are ordered oldest → newest (time ascending).
        """
        tf = timeframe.upper()
        cache_key = f"{symbol}_{tf}"

        # Try MT5 first
        if self._mt5.is_connected():
            raw = self._mt5.get_candles(symbol, tf, count)
            if raw:
                # MT5 returns newest first — reverse to time-ascending
                candles = list(reversed(raw))
                # Persist to DB cache
                self.save_candles(symbol, tf, candles)
                self._in_memory_cache[cache_key] = candles
                return candles[-count:]  # trim to requested count

        # Fallback to DB cache
        cached = self._load_cached_candles(symbol, tf, count)
        if cached:
            self._in_memory_cache[cache_key] = cached
            return cached

        logger.debug(
            "No candles available for %s %s (count=%d)",
            symbol, tf, count,
        )
        return []

    def get_latest_candle(
        self,
        symbol: str,
        timeframe: str = "H1",
    ) -> Optional[Dict]:
        """Return the most recent complete candle, or None."""
        candles = self.get_candles(symbol, timeframe, count=2)
        if len(candles) >= 2:
            return candles[-2]  # second-to-last is the most recent complete
        if len(candles) == 1:
            return candles[0]
        return None

    def get_multi_tf_candles(
        self,
        symbol: str,
        timeframes: Optional[List[str]] = None,
        count: int = 100,
    ) -> Dict[str, List[Dict]]:
        """
        Fetch candles across multiple timeframes.

        Args:
            symbol:     Trading symbol.
            timeframes: List of TF strings.  Defaults to H4, H1, M15.
            count:      Number of candles per timeframe.

        Returns:
            Dict mapping timeframe string → candle list.
        """
        if timeframes is None:
            timeframes = ["H4", "H1", "M15"]

        result: Dict[str, List[Dict]] = {}
        for tf in timeframes:
            result[tf] = self.get_candles(symbol, tf.upper(), count)
        return result

    # ─── Caching ────────────────────────────────────────────────

    def save_candles(
        self,
        symbol: str,
        timeframe: str,
        candles: List[Dict],
    ) -> None:
        """
        Persist candles to the SQLite cache.

        Each candle dict is expected to have a 'time' key (unix
        timestamp) which is converted to an ISO string for the
        database timestamp column.
        """
        if not candles:
            return

        db_rows = []
        for c in candles:
            ts = c.get("time", 0)
            # Convert unix timestamp to ISO string
            if isinstance(ts, (int, float)) and ts > 0:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                ts_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            else:
                ts_str = str(ts)

            db_rows.append({
                "timestamp": ts_str,
                "open": float(c.get("open", 0)),
                "high": float(c.get("high", 0)),
                "low": float(c.get("low", 0)),
                "close": float(c.get("close", 0)),
                "volume": float(c.get("volume", 0)),
            })

        try:
            self._db.cache_candles(symbol, timeframe.upper(), db_rows)
            logger.debug(
                "Cached %d candles for %s %s",
                len(db_rows), symbol, timeframe,
            )
        except Exception as e:
            logger.warning("Failed to cache candles for %s %s: %s", symbol, timeframe, e)

    def _load_cached_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int,
    ) -> List[Dict]:
        """Load candles from the SQLite cache."""
        try:
            records = self._db.get_cached_candles(
                symbol=symbol,
                timeframe=timeframe,
                limit=count,
            )
            if not records:
                return []

            # Convert records to candle dicts (time-ascending)
            candles = []
            for r in records:
                candles.append({
                    "time": r.timestamp,
                    "open": r.open,
                    "high": r.high,
                    "low": r.low,
                    "close": r.close,
                    "volume": r.volume,
                })
            return candles
        except Exception as e:
            logger.debug("Failed to load cached candles: %s", e)
            return []

    # ─── Gap Detection ──────────────────────────────────────────

    def detect_gaps(
        self,
        symbol: str,
        timeframe: str,
    ) -> List[Dict]:
        """
        Find time gaps in cached candle data.

        Returns a list of dicts with 'expected_ts', 'actual_ts', 'gap_bars'.
        """
        candles = self._load_cached_candles(symbol, timeframe, count=500)
        if len(candles) < 2:
            return []

        tf_minutes = TIMEFRAME_MINUTES.get(timeframe.upper(), 60)
        gaps: List[Dict] = []

        for i in range(1, len(candles)):
            prev_ts = self._parse_ts(candles[i - 1]["time"])
            curr_ts = self._parse_ts(candles[i]["time"])
            if prev_ts is None or curr_ts is None:
                continue

            diff_minutes = (curr_ts - prev_ts).total_seconds() / 60.0
            expected_diff = tf_minutes
            # Allow for weekends (Friday close → Sunday open) for D1+
            if timeframe.upper() in ("D1", "W1", "MN1"):
                # Skip weekend gaps — only flag if > 5 expected periods
                if diff_minutes <= expected_diff * 5:
                    continue

            if diff_minutes > expected_diff * 1.5:
                gap_bars = int(diff_minutes / expected_diff) - 1
                gaps.append({
                    "expected_ts": prev_ts.isoformat(),
                    "actual_ts": curr_ts.isoformat(),
                    "gap_bars": gap_bars,
                })

        return gaps

    def fill_gaps(
        self,
        symbol: str,
        timeframe: str,
    ) -> int:
        """
        Attempt to fill data gaps by fetching from MT5.

        Returns the number of additional candles fetched.
        """
        if not self._mt5.is_connected():
            return 0

        gaps = self.detect_gaps(symbol, timeframe)
        if not gaps:
            return 0

        # Fetch a larger batch from MT5 and re-save
        tf = timeframe.upper()
        raw = self._mt5.get_candles(symbol, tf, count=1000)
        if raw:
            candles = list(reversed(raw))
            self.save_candles(symbol, tf, candles)
            return len(candles)
        return 0

    @staticmethod
    def _parse_ts(value) -> Optional[datetime]:
        """Parse a timestamp value (unix int or ISO string) to datetime."""
        if value is None:
            return None
        try:
            if isinstance(value, (int, float)):
                return datetime.fromtimestamp(value, tz=timezone.utc)
            if isinstance(value, str):
                # Try ISO format
                return datetime.fromisoformat(value.replace(" ", "T"))
        except (ValueError, OSError):
            pass
        return None

    # ─── Spread ─────────────────────────────────────────────────

    def get_spread(self, symbol: str) -> float:
        """
        Return the current spread for *symbol*.

        Tries MT5 symbol info first; falls back to 0.0.
        """
        if self._mt5.is_connected():
            info = self._mt5.get_symbol_info(symbol)
            if info:
                return float(info.get("spread", 0.0))
        return 0.0

    # ─── Session Detection ──────────────────────────────────────

    def get_session(self) -> str:
        """
        Determine the current trading session based on UTC hour.

        Returns one of: 'Asian', 'London', 'New York', 'Overlap', 'Closed'.
        """
        utc_hour = datetime.now(timezone.utc).hour

        sessions_active: List[str] = []
        for name, start, end in _SESSION_WINDOWS:
            if start <= end:
                if start <= utc_hour < end:
                    sessions_active.append(name)
            else:
                # Wraps midnight (not needed for current sessions)
                if utc_hour >= start or utc_hour < end:
                    sessions_active.append(name)

        if not sessions_active:
            return "Closed"
        if "Overlap" in sessions_active:
            return "Overlap"
        return sessions_active[0]

    # ─── In-memory Cache Helpers ────────────────────────────────

    def clear_cache(self) -> None:
        """Clear the in-memory candle cache."""
        self._in_memory_cache.clear()

    def get_cached(self, symbol: str, timeframe: str) -> Optional[List[Dict]]:
        """Retrieve candles from in-memory cache if available."""
        return self._in_memory_cache.get(f"{symbol}_{timeframe.upper()}")


# ─── Global singleton accessor ────────────────────────────────

def get_data_manager() -> DataManager:
    return DataManager()
