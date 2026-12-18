# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
r"""
NEXUS AUTO SYSTEM - Feature Engine

Computes ML features from market candle data for signal quality
prediction. Uses the project's existing indicator library for
technical features and adds structure + temporal features.

Phase 1: Real feature computation (indicators + structure + temporal).
         No ML model yet — output is a feature dict/vector for later use.
"""

import logging
import math
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from market.indicators import (
    sma, ema, rsi, macd, bollinger_bands, atr, adx,
    stochastic, pivot_points, vwap, fibonacci_levels,
)

logger = logging.getLogger(__name__)

# Canonical feature name registry — defines the exact order
# and set of features returned by get_feature_vector().
_FEATURE_REGISTRY: List[str] = [
    # Technical indicator features (20)
    "rsi_14",
    "macd_line",
    "macd_signal",
    "macd_histogram",
    "bb_upper_dist_pct",
    "bb_lower_dist_pct",
    "bb_width_pct",
    "atr_14",
    "atr_14_pct",
    "adx_14",
    "plus_di",
    "minus_di",
    "stoch_k",
    "stoch_d",
    "sma_20_dist_pct",
    "sma_50_dist_pct",
    "ema_20_dist_pct",
    "ema_50_dist_pct",
    "vwap_dist_pct",
    "volume_ratio",
    # Market structure features (8)
    "higher_highs_count",
    "lower_lows_count",
    "swing_high_dist_pct",
    "swing_low_dist_pct",
    "body_to_range_ratio",
    "upper_wick_ratio",
    "lower_wick_ratio",
    "momentum_5",
    # Temporal features (5)
    "hour_of_day",
    "day_of_week",
    "is_london_session",
    "is_ny_session",
    "is_overlap_session",
]

# Cache TTL in seconds
_CACHE_TTL = 60.0


class FeatureEngine:
    """
    Compute ML features from candle data.

    Features are grouped into three categories:
    - **Technical**: indicator-based (RSI, MACD, Bollinger, ATR, ADX, etc.)
    - **Structure**: market structure (swing points, wicks, momentum)
    - **Temporal**: time-of-day, session, day-of-week

    Results are cached for 60 seconds to avoid redundant computation.

    Usage::

        engine = FeatureEngine()
        features = engine.compute_features(candles, "EURUSD")
        vector = engine.get_feature_vector(features)
    """

    def __init__(self) -> None:
        # Cache: key = (symbol, len(candles), last_close) -> (features, timestamp)
        self._cache: Dict[str, Tuple[Dict, float]] = {}
        self._cache_hits = 0
        self._cache_misses = 0
        logger.info("FeatureEngine initialized (%d registered features)", len(_FEATURE_REGISTRY))

    # ─── Public API ───────────────────────────────────────────────

    def compute_features(self, candles: List[Dict], symbol: str = "") -> Dict:
        """
        Compute all features for a symbol from its candle data.

        Args:
            candles: List of candle dicts with keys: open, high, low, close, volume.
            symbol: Trading pair identifier (used for cache keying).

        Returns:
            Dict mapping feature name -> float value.
        """
        if not candles:
            logger.warning("compute_features called with empty candles list")
            return {name: 0.0 for name in _FEATURE_REGISTRY}

        # Cache check
        cache_key = self._make_cache_key(candles, symbol)
        if cache_key in self._cache:
            cached_features, cached_time = self._cache[cache_key]
            if time.time() - cached_time < _CACHE_TTL:
                self._cache_hits += 1
                return cached_features

        self._cache_misses += 1

        technical = self.compute_technical_features(candles)
        structure = self.compute_structure_features(candles)
        temporal = self.compute_temporal_features()

        features: Dict[str, float] = {}
        features.update(technical)
        features.update(structure)
        features.update(temporal)

        # Cache the result
        self._cache[cache_key] = (features, time.time())

        # Prune old cache entries
        if len(self._cache) > 10000:
            self._prune_cache()

        logger.debug("Computed %d features for %s (%d candles)",
                      len(features), symbol, len(candles))
        return features

    def compute_technical_features(self, candles: List[Dict]) -> Dict:
        """
        Compute indicator-based features from candles.

        Returns:
            Dict of technical feature name -> float.
        """
        features: Dict[str, float] = {name: 0.0 for name in _FEATURE_REGISTRY[:20]}
        n = len(candles)
        if n < 2:
            return features

        last_close = float(candles[-1]["close"])
        if last_close == 0:
            return features

        try:
            # RSI
            rsi_vals = rsi(candles, period=14)
            features["rsi_14"] = rsi_vals[-1] if rsi_vals else 50.0

            # MACD
            macd_line, signal_line, histogram = macd(candles)
            features["macd_line"] = macd_line[-1] if macd_line else 0.0
            features["macd_signal"] = signal_line[-1] if signal_line else 0.0
            features["macd_histogram"] = histogram[-1] if histogram else 0.0

            # Bollinger Bands
            upper, middle, lower = bollinger_bands(candles, period=20, std_dev=2.0)
            if middle[-1] > 0:
                features["bb_upper_dist_pct"] = (upper[-1] - last_close) / middle[-1] * 100.0
                features["bb_lower_dist_pct"] = (last_close - lower[-1]) / middle[-1] * 100.0
                features["bb_width_pct"] = (upper[-1] - lower[-1]) / middle[-1] * 100.0

            # ATR
            atr_vals = atr(candles, period=14)
            features["atr_14"] = atr_vals[-1] if atr_vals else 0.0
            if last_close > 0:
                features["atr_14_pct"] = atr_vals[-1] / last_close * 100.0 if atr_vals else 0.0

            # ADX
            adx_vals, plus_di, minus_di = adx(candles, period=14)
            features["adx_14"] = adx_vals[-1] if adx_vals else 0.0
            features["plus_di"] = plus_di[-1] if plus_di else 0.0
            features["minus_di"] = minus_di[-1] if minus_di else 0.0

            # Stochastic
            k_vals, d_vals = stochastic(candles, k_period=14, d_period=3)
            features["stoch_k"] = k_vals[-1] if k_vals else 50.0
            features["stoch_d"] = d_vals[-1] if d_vals else 50.0

            # Moving average distances
            sma20 = sma(candles, period=20)
            sma50 = sma(candles, period=50) if n >= 50 else [0.0] * n
            ema20 = ema(candles, period=20)
            ema50 = ema(candles, period=50) if n >= 50 else [0.0] * n

            if sma20[-1] > 0:
                features["sma_20_dist_pct"] = (last_close - sma20[-1]) / sma20[-1] * 100.0
            if sma50[-1] > 0:
                features["sma_50_dist_pct"] = (last_close - sma50[-1]) / sma50[-1] * 100.0
            if ema20[-1] > 0:
                features["ema_20_dist_pct"] = (last_close - ema20[-1]) / ema20[-1] * 100.0
            if ema50[-1] > 0:
                features["ema_50_dist_pct"] = (last_close - ema50[-1]) / ema50[-1] * 100.0

            # VWAP distance
            vwap_vals = vwap(candles)
            if vwap_vals[-1] > 0:
                features["vwap_dist_pct"] = (last_close - vwap_vals[-1]) / vwap_vals[-1] * 100.0

            # Volume ratio (current vs 20-period average)
            volumes = [float(c.get("volume", 0)) for c in candles]
            if n >= 20:
                avg_vol = sum(volumes[-20:]) / 20.0
                features["volume_ratio"] = volumes[-1] / avg_vol if avg_vol > 0 else 1.0
            else:
                features["volume_ratio"] = 1.0

        except Exception as e:
            logger.error("Error computing technical features: %s", e)

        return features

    def compute_structure_features(self, candles: List[Dict]) -> Dict:
        """
        Compute market structure features from candles.

        Analyzes swing points, wick ratios, body characteristics,
        and short-term momentum.

        Returns:
            Dict of structure feature name -> float.
        """
        # Initialize structure features (indices 20-27 in registry)
        feature_names = _FEATURE_REGISTRY[20:28]
        features: Dict[str, float] = {name: 0.0 for name in feature_names}

        n = len(candles)
        if n < 5:
            return features

        try:
            highs = [float(c["high"]) for c in candles]
            lows = [float(c["low"]) for c in candles]
            last_close = float(candles[-1]["close"])
            last_open = float(candles[-1]["open"])
            last_high = float(candles[-1]["high"])
            last_low = float(candles[-1]["low"])
            last_range = last_high - last_low

            # Higher highs / lower lows count over last 20 candles
            lookback = min(20, n - 1)
            hh_count = 0
            ll_count = 0
            for i in range(n - lookback, n):
                if i > 0:
                    if highs[i] > highs[i - 1]:
                        hh_count += 1
                    if lows[i] < lows[i - 1]:
                        ll_count += 1
            features["higher_highs_count"] = float(hh_count)
            features["lower_lows_count"] = float(ll_count)

            # Swing high / low detection (last 20 candles)
            swing_high = max(highs[-lookback:]) if lookback > 0 else last_high
            swing_low = min(lows[-lookback:]) if lookback > 0 else last_low
            if last_close > 0:
                features["swing_high_dist_pct"] = (swing_high - last_close) / last_close * 100.0
                features["swing_low_dist_pct"] = (last_close - swing_low) / last_close * 100.0

            # Candle body and wick ratios
            body = abs(last_close - last_open)
            if last_range > 0:
                features["body_to_range_ratio"] = body / last_range
                features["upper_wick_ratio"] = (last_high - max(last_close, last_open)) / last_range
                features["lower_wick_ratio"] = (min(last_close, last_open) - last_low) / last_range

            # Short-term momentum (5-candle ROC)
            if n >= 6 and candles[-6]["close"] > 0:
                prev_close = float(candles[-6]["close"])
                features["momentum_5"] = (last_close - prev_close) / prev_close * 100.0

        except Exception as e:
            logger.error("Error computing structure features: %s", e)

        return features

    def compute_temporal_features(self) -> Dict:
        """
        Compute time-based features from the current UTC time.

        Returns:
            Dict of temporal feature name -> float.
        """
        feature_names = _FEATURE_REGISTRY[28:]
        features: Dict[str, float] = {name: 0.0 for name in feature_names}

        now = datetime.utcnow()
        hour = now.hour
        dow = now.weekday()  # 0=Monday

        # Normalized features
        features["hour_of_day"] = hour / 23.0
        features["day_of_week"] = dow / 6.0

        # Session flags
        features["is_london_session"] = 1.0 if 7 <= hour < 16 else 0.0
        features["is_ny_session"] = 1.0 if 12 <= hour < 21 else 0.0
        features["is_overlap_session"] = 1.0 if 12 <= hour < 16 else 0.0

        return features

    def get_feature_names(self) -> List[str]:
        """Return the canonical ordered list of all feature names."""
        return list(_FEATURE_REGISTRY)

    def get_feature_vector(self, features_dict: Dict[str, float]) -> List[float]:
        """
        Convert a feature dict to a fixed-order float vector.

        Missing features default to 0.0.

        Args:
            features_dict: Output from ``compute_features``.

        Returns:
            List of floats in the canonical feature order.
        """
        return [float(features_dict.get(name, 0.0)) for name in _FEATURE_REGISTRY]

    # ─── Cache ─────────────────────────────────────────────────────

    def _make_cache_key(self, candles: List[Dict], symbol: str) -> str:
        """Build a cache key from symbol, candle count, and last close."""
        last_close = float(candles[-1]["close"]) if candles else 0.0
        return f"{symbol}:{len(candles)}:{last_close:.6f}"

    def _prune_cache(self) -> None:
        """Remove expired entries from the cache."""
        now = time.time()
        expired = [k for k, (_, ts) in self._cache.items() if now - ts > _CACHE_TTL]
        for k in expired:
            del self._cache[k]
        logger.debug("Cache pruned: %d expired entries removed", len(expired))

    def get_cache_stats(self) -> Dict:
        """Return cache hit/miss statistics."""
        total = self._cache_hits + self._cache_misses
        return {
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "hit_rate": self._cache_hits / total if total > 0 else 0.0,
            "cache_size": len(self._cache),
        }
