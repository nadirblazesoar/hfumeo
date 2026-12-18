"""
NEXUS AUTO SYSTEM - Market Structure Analysis

Analyzes price structure for Smart Money Concepts (SMC), swing detection,
trend identification, support/resistance, order blocks, fair value gaps,
Break of Structure (BOS), and Change of Character (CHoCH).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from market.indicators import atr


# ─── Trading Session Definitions (UTC hours) ─────────────────────

SESSIONS: Dict[str, Tuple[int, int]] = {
    "asian":     (0, 9),      # 00:00 – 09:00 UTC
    "london":    (7, 16),     # 07:00 – 16:00 UTC
    "new_york":  (12, 21),   # 12:00 – 21:00 UTC
}


class MarketStructure:
    """
    Analyzes raw candle data for price structure patterns.

    All methods accept a list of candle dicts (with at least
    'open', 'high', 'low', 'close') and return structured results.
    No side-effects — pure analysis.
    """

    # ─── Swing Detection ─────────────────────────────────────────

    def find_swing_highs(
        self,
        candles: List[Dict],
        lookback: int = 5,
    ) -> List[Tuple[int, float]]:
        """
        Identify swing-high points.

        A swing high at index *i* means candle[i].high is the highest
        high among candles [i-lookback … i+lookback].

        Returns:
            List of (index, price) tuples.
        """
        if len(candles) < 2 * lookback + 1:
            return []

        results: List[Tuple[int, float]] = []
        for i in range(lookback, len(candles) - lookback):
            pivot_high = float(candles[i]["high"])
            is_swing = True
            for j in range(i - lookback, i + lookback + 1):
                if j == i:
                    continue
                if float(candles[j]["high"]) >= pivot_high:
                    is_swing = False
                    break
            if is_swing:
                results.append((i, pivot_high))
        return results

    def find_swing_lows(
        self,
        candles: List[Dict],
        lookback: int = 5,
    ) -> List[Tuple[int, float]]:
        """
        Identify swing-low points.

        A swing low at index *i* means candle[i].low is the lowest
        low among candles [i-lookback … i+lookback].

        Returns:
            List of (index, price) tuples.
        """
        if len(candles) < 2 * lookback + 1:
            return []

        results: List[Tuple[int, float]] = []
        for i in range(lookback, len(candles) - lookback):
            pivot_low = float(candles[i]["low"])
            is_swing = True
            for j in range(i - lookback, i + lookback + 1):
                if j == i:
                    continue
                if float(candles[j]["low"]) <= pivot_low:
                    is_swing = False
                    break
            if is_swing:
                results.append((i, pivot_low))
        return results

    # ─── Trend Identification ─────────────────────────────────────

    def identify_trend(
        self,
        candles: List[Dict],
    ) -> str:
        """
        Determine overall trend using swing-point analysis.

        Compares the most recent two swing highs and swing lows.
        Returns one of: 'bullish', 'bearish', 'ranging'.
        """
        if len(candles) < 20:
            return "ranging"

        swing_highs = self.find_swing_highs(candles, lookback=5)
        swing_lows = self.find_swing_lows(candles, lookback=5)

        if len(swing_highs) < 2 and len(swing_lows) < 2:
            return "ranging"

        # Use the two most recent swing highs
        bullish_count = 0
        bearish_count = 0

        if len(swing_highs) >= 2:
            last_two = swing_highs[-2:]
            if last_two[1][1] > last_two[0][1]:
                bullish_count += 1
            elif last_two[1][1] < last_two[0][1]:
                bearish_count += 1

        if len(swing_lows) >= 2:
            last_two = swing_lows[-2:]
            if last_two[1][1] > last_two[0][1]:
                bullish_count += 1
            elif last_two[1][1] < last_two[0][1]:
                bearish_count += 1

        if bullish_count >= 2:
            return "bullish"
        if bearish_count >= 2:
            return "bearish"

        # Also consider a simple price-vs-EMA-50 check
        closes = [float(c["close"]) for c in candles]
        if len(closes) >= 50:
            ema50 = self._simple_ema(closes, 50)
            current_price = closes[-1]
            if current_price > ema50:
                bullish_count += 1
            else:
                bearish_count += 1

        if bullish_count > bearish_count:
            return "bullish"
        if bearish_count > bullish_count:
            return "bearish"
        return "ranging"

    @staticmethod
    def _simple_ema(data: List[float], period: int) -> float:
        """Compute the last EMA value for a list of floats."""
        if len(data) < period:
            return data[-1] if data else 0.0
        k = 2.0 / (period + 1)
        val = sum(data[:period]) / period
        for i in range(period, len(data)):
            val = data[i] * k + val * (1 - k)
        return val

    # ─── Support / Resistance ─────────────────────────────────────

    def find_support_levels(
        self,
        candles: List[Dict],
        min_touches: int = 2,
        tolerance_pct: float = 0.15,
    ) -> List[float]:
        """
        Identify support levels from swing lows.

        Clusters swing lows that are within *tolerance_pct* % of each
        other and returns the average price of clusters with >=
        *min_touches* touches.
        """
        swing_lows = self.find_swing_lows(candles, lookback=5)
        if not swing_lows:
            return []

        return self._cluster_levels(
            [price for _, price in swing_lows],
            min_touches,
            tolerance_pct,
        )

    def find_resistance_levels(
        self,
        candles: List[Dict],
        min_touches: int = 2,
        tolerance_pct: float = 0.15,
    ) -> List[float]:
        """
        Identify resistance levels from swing highs.

        See :meth:`find_support_levels` for clustering logic.
        """
        swing_highs = self.find_swing_highs(candles, lookback=5)
        if not swing_highs:
            return []

        return self._cluster_levels(
            [price for _, price in swing_highs],
            min_touches,
            tolerance_pct,
        )

    @staticmethod
    def _cluster_levels(
        prices: List[float],
        min_touches: int,
        tolerance_pct: float,
    ) -> List[float]:
        """
        Cluster nearby price levels.

        Two prices are in the same cluster if they differ by less
        than *tolerance_pct* percent of the first price.
        Returns cluster centroids sorted ascending.
        """
        if not prices:
            return []

        clusters: List[List[float]] = []
        for price in prices:
            placed = False
            for cluster in clusters:
                centroid = sum(cluster) / len(cluster)
                if centroid > 0 and abs(price - centroid) / centroid * 100 < tolerance_pct:
                    cluster.append(price)
                    placed = True
                    break
            if not placed:
                clusters.append([price])

        result = []
        for cluster in clusters:
            if len(cluster) >= min_touches:
                result.append(sum(cluster) / len(cluster))

        return sorted(result)

    # ─── Break of Structure (BOS) ─────────────────────────────────

    def detect_bos(
        self,
        candles: List[Dict],
        current_trend: str,
    ) -> Optional[Dict]:
        """
        Detect Break of Structure (BOS).

        In a bullish trend: price breaks above the most recent swing high.
        In a bearish trend: price breaks below the most recent swing low.

        Returns:
            Dict with 'type', 'index', 'price', 'broken_level' or None.
        """
        if len(candles) < 10:
            return None

        if current_trend == "bullish":
            swing_highs = self.find_swing_highs(candles, lookback=3)
            if len(swing_highs) < 2:
                return None
            # The second-to-last swing high is the level to break
            last_two = swing_highs[-2:]
            level_idx, level_price = last_two[0]
            # Check if the break happened after that swing
            for i in range(level_idx + 1, len(candles)):
                if float(candles[i]["close"]) > level_price:
                    return {
                        "type": "bullish_bos",
                        "index": i,
                        "price": float(candles[i]["close"]),
                        "broken_level": level_price,
                        "broken_index": level_idx,
                    }

        elif current_trend == "bearish":
            swing_lows = self.find_swing_lows(candles, lookback=3)
            if len(swing_lows) < 2:
                return None
            last_two = swing_lows[-2:]
            level_idx, level_price = last_two[0]
            for i in range(level_idx + 1, len(candles)):
                if float(candles[i]["close"]) < level_price:
                    return {
                        "type": "bearish_bos",
                        "index": i,
                        "price": float(candles[i]["close"]),
                        "broken_level": level_price,
                        "broken_index": level_idx,
                    }

        return None

    # ─── Change of Character (CHoCH) ──────────────────────────────

    def detect_choch(
        self,
        candles: List[Dict],
        current_trend: str,
    ) -> Optional[Dict]:
        """
        Detect Change of Character (CHoCH).

        In a bullish trend: price breaks below the most recent swing low.
        In a bearish trend: price breaks above the most recent swing high.

        This signals a *potential* trend reversal.

        Returns:
            Dict with 'type', 'index', 'price', 'broken_level' or None.
        """
        if len(candles) < 10:
            return None

        if current_trend == "bullish":
            # CHoCH = price breaks below recent swing low
            swing_lows = self.find_swing_lows(candles, lookback=3)
            if len(swing_lows) < 1:
                return None
            level_idx, level_price = swing_lows[-1]
            for i in range(level_idx + 1, len(candles)):
                if float(candles[i]["close"]) < level_price:
                    return {
                        "type": "bearish_choch",
                        "index": i,
                        "price": float(candles[i]["close"]),
                        "broken_level": level_price,
                        "broken_index": level_idx,
                    }

        elif current_trend == "bearish":
            # CHoCH = price breaks above recent swing high
            swing_highs = self.find_swing_highs(candles, lookback=3)
            if len(swing_highs) < 1:
                return None
            level_idx, level_price = swing_highs[-1]
            for i in range(level_idx + 1, len(candles)):
                if float(candles[i]["close"]) > level_price:
                    return {
                        "type": "bullish_choch",
                        "index": i,
                        "price": float(candles[i]["close"]),
                        "broken_level": level_price,
                        "broken_index": level_idx,
                    }

        return None

    # ─── Order Blocks ─────────────────────────────────────────────

    def find_order_blocks(
        self,
        candles: List[Dict],
        trend: str,
    ) -> List[Dict]:
        """
        Identify order blocks based on the last significant move.

        A **bullish order block** is the last bearish candle before a
        bullish move that breaks structure.  A **bearish order block**
        is the last bullish candle before a bearish move that breaks
        structure.

        Returns:
            List of dicts with: 'type', 'start_idx', 'end_idx',
            'high', 'low', 'midpoint', 'mitigated'.
        """
        blocks: List[Dict] = []
        if len(candles) < 5:
            return blocks

        swing_highs = self.find_swing_highs(candles, lookback=3)
        swing_lows = self.find_swing_lows(candles, lookback=3)

        if trend == "bullish" and len(swing_lows) >= 2:
            # Find the most recent swing low and the preceding one
            last_sl = swing_lows[-1]
            prev_sl = swing_lows[-2]
            # The bullish order block is the last bearish candle
            # before the upward move from prev_sl to last_sl
            start = prev_sl[0]
            end = last_sl[0]
            for i in range(end - 1, start - 1, -1):
                if float(candles[i]["close"]) < float(candles[i]["open"]):
                    ob_high = float(candles[i]["high"])
                    ob_low = float(candles[i]["low"])
                    blocks.append({
                        "type": "bullish_ob",
                        "start_idx": i,
                        "end_idx": i,
                        "high": ob_high,
                        "low": ob_low,
                        "midpoint": (ob_high + ob_low) / 2.0,
                        "mitigated": float(candles[-1]["low"]) <= ob_high,
                    })
                    break

        elif trend == "bearish" and len(swing_highs) >= 2:
            last_sh = swing_highs[-1]
            prev_sh = swing_highs[-2]
            start = prev_sh[0]
            end = last_sh[0]
            for i in range(end - 1, start - 1, -1):
                if float(candles[i]["close"]) > float(candles[i]["open"]):
                    ob_high = float(candles[i]["high"])
                    ob_low = float(candles[i]["low"])
                    blocks.append({
                        "type": "bearish_ob",
                        "start_idx": i,
                        "end_idx": i,
                        "high": ob_high,
                        "low": ob_low,
                        "midpoint": (ob_high + ob_low) / 2.0,
                        "mitigated": float(candles[-1]["high"]) >= ob_low,
                    })
                    break

        return blocks

    # ─── Fair Value Gaps (FVG) ─────────────────────────────────────

    def find_fvg(
        self,
        candles: List[Dict],
        min_gap_pct: float = 0.01,
    ) -> List[Dict]:
        """
        Detect Fair Value Gaps (imbalance zones).

        A bullish FVG: candle[i-2].high < candle[i].low
        (gap between candle 2 bars ago and the current candle).
        A bearish FVG: candle[i-2].low > candle[i].high

        Returns:
            List of dicts with: 'type', 'index', 'top', 'bottom',
            'midpoint', 'size_pct'.
        """
        if len(candles) < 3:
            return []

        fvgs: List[Dict] = []
        for i in range(2, len(candles)):
            c0 = candles[i - 2]
            c1 = candles[i - 1]
            c2 = candles[i]

            h0 = float(c0["high"])
            l0 = float(c0["low"])
            h2 = float(c2["high"])
            l2 = float(c2["low"])

            # Bullish FVG: gap up
            if l2 > h0:
                size_pct = (l2 - h0) / h0 * 100 if h0 > 0 else 0
                if size_pct >= min_gap_pct:
                    fvgs.append({
                        "type": "bullish_fvg",
                        "index": i,
                        "top": l2,
                        "bottom": h0,
                        "midpoint": (l2 + h0) / 2.0,
                        "size_pct": round(size_pct, 4),
                    })

            # Bearish FVG: gap down
            if h2 < l0:
                size_pct = (l0 - h2) / l0 * 100 if l0 > 0 else 0
                if size_pct >= min_gap_pct:
                    fvgs.append({
                        "type": "bearish_fvg",
                        "index": i,
                        "top": l0,
                        "bottom": h2,
                        "midpoint": (l0 + h2) / 2.0,
                        "size_pct": round(size_pct, 4),
                    })

        return fvgs

    # ─── Session Identification ────────────────────────────────────

    @staticmethod
    def identify_session(session_name: str) -> Tuple[int, int]:
        """
        Return the (start_hour_utc, end_hour_utc) for a trading session.

        Supported session names (case-insensitive):
            'asian', 'london', 'new_york', 'ny'
        """
        key = session_name.lower().replace(" ", "_")
        # Handle common aliases
        if key == "ny":
            key = "new_york"
        if key in SESSIONS:
            return SESSIONS[key]
        raise ValueError(
            f"Unknown session: {session_name!r}. "
            f"Valid: {list(SESSIONS.keys())}"
        )
