"""
NEXUS AUTO SYSTEM - Breakout Strategy

Identifies support/resistance levels and detects breakouts with
volume confirmation. Trades the initial breakout move and re-tests.

Logic:
1. Identify key S/R levels from swing highs/lows over N candles
2. Detect consolidation (range-bound price with low ATR)
3. Entry: Breakout candle closing beyond S/R with above-average volume
4. Confirmation: Re-test of broken level as new support/resistance
5. SL: Inside the broken level, TP: 2-3x the range height
"""

from typing import Any, Dict, List, Optional, Tuple

from .base_strategy import BaseStrategy, SignalDict


class BreakoutStrategy(BaseStrategy):
    """
    Support/Resistance breakout strategy.

    Detects horizontal consolidation zones and trades breakouts
    from those zones when price closes beyond S/R with volume.

    Parameters (config_params):
        sr_lookback: Number of candles to scan for S/R levels (default: 50)
        min_touches: Minimum touches of S/R level to be valid (default: 2)
        min_consolidation: Min candles in consolidation zone (default: 10)
        atr_period: ATR calculation period (default: 14)
        volume_multiplier: Breakout volume must exceed avg * this (default: 1.5)
        tp_multiplier: TP = range_height * this multiplier (default: 2.0)
        max_spread_pct: Max spread as % of range for valid breakout (default: 0.5)
    """

    def __init__(self, name: str = "breakout", config_params: Optional[Dict[str, Any]] = None):
        params = config_params or {}
        super().__init__(name, params)

        self._sr_lookback: int = int(params.get("sr_lookback", 50))
        self._min_touches: int = int(params.get("min_touches", 2))
        self._min_consolidation: int = int(params.get("min_consolidation", 10))
        self._atr_period: int = int(params.get("atr_period", 14))
        self._volume_multiplier: float = float(params.get("volume_multiplier", 1.5))
        self._tp_multiplier: float = float(params.get("tp_multiplier", 2.0))
        self._max_spread_pct: float = float(params.get("max_spread_pct", 0.5))

    # ─── Required Interface ─────────────────────────────────────

    def get_required_timeframes(self) -> List[str]:
        return ["H4", "H1"]

    def get_required_indicators(self) -> List[str]:
        return [
            "Swing_HL",
            "Support_Resistance",
            f"ATR_{self._atr_period}",
            "Volume_Profile",
            "Consolidation_Zone",
        ]

    def _min_candles(self) -> int:
        return self._sr_lookback + self._atr_period + 10

    # ─── Core Analysis ──────────────────────────────────────────

    def analyze(
        self,
        candles: List[Dict[str, Any]],
        symbol: str,
        timeframe: str,
    ) -> Optional[SignalDict]:
        """
        Analyze candles for breakout signals.

        Returns SignalDict on breakout detection or None.
        """
        if len(candles) < self._min_candles():
            return None

        closes = self._closes(candles)
        current_close = closes[-1]
        current_candle = candles[-1]

        # ── 1. Detect swing points for S/R ──
        swing_highs, swing_lows = self._detect_swing_points(
            candles, lookback=5
        )

        # ── 2. Build support/resistance levels ──
        support_levels = self._build_sr_levels(
            swing_lows, self._sr_lookback, self._min_touches
        )
        resistance_levels = self._build_sr_levels(
            swing_highs, self._sr_lookback, self._min_touches
        )

        if not support_levels and not resistance_levels:
            return None

        # ── 3. Detect consolidation ──
        consolidation = self._detect_consolidation(
            candles, support_levels, resistance_levels
        )

        # ── 4. Calculate ATR ──
        atr = self._calculate_atr(candles, self._atr_period)

        # ── 5. Calculate volume profile ──
        avg_volume = self._average_volume(candles, 20)
        current_volume = current_candle.get("volume", 0)

        # ── 6. Check for breakout ──
        return self._check_breakout(
            candles, symbol, timeframe,
            current_candle, current_close,
            support_levels, resistance_levels,
            consolidation, atr, avg_volume, current_volume,
        )

    # ─── Swing Point Detection ─────────────────────────────────

    @staticmethod
    def _detect_swing_points(
        candles: List[Dict],
        lookback: int,
    ) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
        """
        Identify swing highs and lows using pivot detection.
        A swing high has higher high than 'lookback' bars on each side.
        A swing low has lower low than 'lookback' bars on each side.
        """
        n = len(candles)
        swing_highs = []
        swing_lows = []

        for i in range(lookback, n - lookback):
            is_high = True
            is_low = True

            for j in range(i - lookback, i + lookback + 1):
                if j == i:
                    continue
                if candles[j]["high"] >= candles[i]["high"]:
                    is_high = False
                if candles[j]["low"] <= candles[i]["low"]:
                    is_low = False
                if not is_high and not is_low:
                    break

            if is_high:
                swing_highs.append((i, candles[i]["high"]))
            if is_low:
                swing_lows.append((i, candles[i]["low"]))

        return swing_highs, swing_lows

    # ─── Support/Resistance Level Construction ──────────────────

    def _build_sr_levels(
        self,
        swing_points: List[Tuple[int, float]],
        max_lookback: int,
        min_touches: int,
    ) -> List[Dict[str, Any]]:
        """
        Build significant S/R levels from swing points.

        Clusters nearby swing points together (within ATR threshold)
        and counts how many times price touched that level.

        Returns list of level dicts: {'price', 'touches', 'strength', 'indices'}
        """
        if not swing_points:
            return []

        n = len(swing_points)
        levels = []
        used = set()

        for i in range(n):
            if i in used:
                continue

            idx_i, price_i = swing_points[i]
            cluster_indices = [idx_i]
            cluster_prices = [price_i]

            for j in range(i + 1, n):
                if j in used:
                    continue
                idx_j, price_j = swing_points[j]
                # Cluster if within 0.5% of each other
                avg = (price_i + price_j) / 2
                if avg > 0 and abs(price_i - price_j) / avg < 0.005:
                    cluster_indices.append(idx_j)
                    cluster_prices.append(price_j)
                    used.add(j)

            # Only keep levels with enough touches
            touches = len(cluster_indices)
            if touches >= min_touches:
                avg_price = sum(cluster_prices) / len(cluster_prices)
                levels.append({
                    "price": avg_price,
                    "touches": touches,
                    "strength": touches,  # Higher = stronger
                    "indices": cluster_indices,
                })

            used.add(i)

        # Sort by strength descending
        levels.sort(key=lambda l: l["strength"], reverse=True)
        return levels

    # ─── Consolidation Detection ─────────────────────────────────

    def _detect_consolidation(
        self,
        candles: List[Dict],
        support_levels: List[Dict],
        resistance_levels: List[Dict],
    ) -> Optional[Dict[str, Any]]:
        """
        Detect if price is consolidating between support and resistance.

        Consolidation criteria:
        - Price has been range-bound between nearest S/R for min_consolidation candles
        - ATR is decreasing (range narrowing)
        - Price touches both S and R (bouncing between)

        Returns consolidation info dict or None if not consolidating.
        """
        if not support_levels or not resistance_levels:
            return None

        n = len(candles)
        # Use the strongest (most touched) levels
        nearest_support = support_levels[0]["price"]
        nearest_resistance = resistance_levels[0]["price"]

        range_height = nearest_resistance - nearest_support
        if range_height <= 0:
            return None

        # Check if recent candles are within the range
        consolidation_count = 0
        touches_support = 0
        touches_resistance = 0
        recent_candles = candles[-self._min_consolidation:]

        for c in recent_candles:
            low = c["low"]
            high = c["high"]

            if low >= nearest_support and high <= nearest_resistance:
                consolidation_count += 1

            # Count touches (within 0.1% of level)
            if abs(low - nearest_support) / nearest_support < 0.001:
                touches_support += 1
            if abs(high - nearest_resistance) / nearest_resistance < 0.001:
                touches_resistance += 1

        # Need most candles in range + touches on both sides
        if consolidation_count >= self._min_consolidation * 0.7 and touches_support > 0 and touches_resistance > 0:
            return {
                "support": nearest_support,
                "resistance": nearest_resistance,
                "range_height": range_height,
                "consolidation_bars": consolidation_count,
                "support_touches": touches_support,
                "resistance_touches": touches_resistance,
            }

        return None

    # ─── ATR Calculation ─────────────────────────────────────────

    @staticmethod
    def _calculate_atr(candles: List[Dict], period: int) -> float:
        """
        Calculate Average True Range.

        TR = max(high - low, |high - prev_close|, |low - prev_close|)
        ATR = average of last 'period' TR values.
        """
        if len(candles) < period + 1:
            return 0.0

        true_ranges = []
        for i in range(1, len(candles)):
            high = candles[i]["high"]
            low = candles[i]["low"]
            prev_close = candles[i - 1]["close"]

            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close),
            )
            true_ranges.append(tr)

        return sum(true_ranges[-period:]) / period

    # ─── Volume Helpers ─────────────────────────────────────────

    @staticmethod
    def _average_volume(candles: List[Dict], period: int) -> float:
        """Calculate average volume over the last N candles."""
        if len(candles) < period:
            period = len(candles)
        if period == 0:
            return 0.0
        return sum(c.get("volume", 0) for c in candles[-period:]) / period

    # ─── Breakout Detection ────────────────────────────────────

    def _check_breakout(
        self,
        candles: List[Dict],
        symbol: str,
        timeframe: str,
        current_candle: Dict,
        current_close: float,
        support_levels: List[Dict],
        resistance_levels: List[Dict],
        consolidation: Optional[Dict],
        atr: float,
        avg_volume: float,
        current_volume: float,
    ) -> Optional[SignalDict]:
        """
        Check if current candle represents a valid breakout.

        Criteria:
        1. Candle closes beyond a key S/R level
        2. Volume is above average (confirming institutional interest)
        3. Bonus: consolidation was detected before breakout
        4. Bonus: candle body is large relative to average

        Returns SignalDict or None.
        """
        if atr <= 0:
            return None

        body_size = abs(current_candle["close"] - current_candle["open"])
        avg_body = self._avg_body_size(candles[-20:])

        # ── Check bullish breakout (above resistance) ──
        for level in resistance_levels:
            level_price = level["price"]
            # Candle closes above resistance
            if current_close > level_price and current_candle["open"] <= level_price:
                volume_ok = current_volume > avg_volume * self._volume_multiplier
                body_ok = body_size > avg_body * 1.2

                if not volume_ok and not body_ok:
                    continue

                # Calculate confidence
                confidence = 0.3  # Base

                if volume_ok:
                    confidence += 0.25
                    if current_volume > avg_volume * self._volume_multiplier * 1.5:
                        confidence += 0.1

                if body_ok:
                    confidence += 0.15

                # Consolidation bonus
                if consolidation and abs(level_price - consolidation["resistance"]) / level_price < 0.002:
                    confidence += 0.15
                    conf_range = consolidation

                # Level strength bonus
                strength_bonus = min(0.1, level["strength"] * 0.02)
                confidence += strength_bonus

                confidence = min(1.0, confidence)

                if confidence < 0.3:
                    continue

                # Calculate SL/TP
                sl = level_price - atr * 0.5
                tp = level_price + (consolidation["range_height"] if consolidation else atr * 2) * self._tp_multiplier

                return SignalDict(
                    symbol=symbol,
                    direction="BUY",
                    entry_price=round(current_close, 5),
                    sl=round(sl, 5),
                    tp=round(tp, 5),
                    strategy_name=self.name,
                    timeframe=timeframe,
                    confidence=round(confidence, 3),
                    metadata={
                        "signal_type": "breakout_buy",
                        "broken_level": level_price,
                        "level_touches": level["strength"],
                        "volume_ratio": round(current_volume / max(avg_volume, 1), 2),
                        "atr": round(atr, 5),
                        "consolidation": consolidation is not None,
                        "conf_range_height": round(consolidation["range_height"], 5) if consolidation else 0,
                    },
                )

        # ── Check bearish breakout (below support) ──
        for level in support_levels:
            level_price = level["price"]
            if current_close < level_price and current_candle["open"] >= level_price:
                volume_ok = current_volume > avg_volume * self._volume_multiplier
                body_ok = body_size > avg_body * 1.2

                if not volume_ok and not body_ok:
                    continue

                confidence = 0.3

                if volume_ok:
                    confidence += 0.25
                    if current_volume > avg_volume * self._volume_multiplier * 1.5:
                        confidence += 0.1

                if body_ok:
                    confidence += 0.15

                if consolidation and abs(level_price - consolidation["support"]) / level_price < 0.002:
                    confidence += 0.15

                strength_bonus = min(0.1, level["strength"] * 0.02)
                confidence += strength_bonus
                confidence = min(1.0, confidence)

                if confidence < 0.3:
                    continue

                sl = level_price + atr * 0.5
                tp = level_price - (consolidation["range_height"] if consolidation else atr * 2) * self._tp_multiplier

                return SignalDict(
                    symbol=symbol,
                    direction="SELL",
                    entry_price=round(current_close, 5),
                    sl=round(sl, 5),
                    tp=round(tp, 5),
                    strategy_name=self.name,
                    timeframe=timeframe,
                    confidence=round(confidence, 3),
                    metadata={
                        "signal_type": "breakout_sell",
                        "broken_level": level_price,
                        "level_touches": level["strength"],
                        "volume_ratio": round(current_volume / max(avg_volume, 1), 2),
                        "atr": round(atr, 5),
                        "consolidation": consolidation is not None,
                        "conf_range_height": round(consolidation["range_height"], 5) if consolidation else 0,
                    },
                )

        return None

    @staticmethod
    def _avg_body_size(candles: List[Dict]) -> float:
        """Average candle body size (|close - open|)."""
        if not candles:
            return 0.0
        return sum(abs(c["close"] - c["open"]) for c in candles) / len(candles)
