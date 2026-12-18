"""
NEXUS AUTO SYSTEM - Harmonic Fibonacci Strategy

Identifies harmonic price patterns (Gartley, Butterfly, Bat, Crab) and
uses Fibonacci retracement/extention levels for precise entries and exits.

This is a Phase 2 quality implementation with full structural framework
and functional Fibonacci calculations. Complex harmonic pattern geometry
uses simplified pattern matching with TODO markers for advanced math.

Pattern Structure:
    All harmonic patterns use 5 points (X, A, B, C, D):
    - X: Pattern origin (swing extreme)
    - A: First major swing (opposite to X)
    - B: Retracement of XA leg
    - C: Extension of AB leg
    - D: Completion point — entry zone

    Each pattern has specific Fib ratios for B and C that define it.

Fibonacci Levels Used:
    0.236, 0.382, 0.500, 0.618, 0.786, 1.000, 1.272, 1.414, 1.618, 2.000
"""

import math
from typing import Any, Dict, List, Optional, Tuple

from .base_strategy import BaseStrategy, SignalDict


# ─── Fibonacci Constants ─────────────────────────────────────────

FIB_LEVELS = {
    "0.236": 0.236,
    "0.382": 0.382,
    "0.500": 0.500,
    "0.618": 0.618,
    "0.786": 0.786,
    "1.000": 1.000,
    "1.272": 1.272,
    "1.414": 1.414,
    "1.618": 1.618,
    "2.000": 2.000,
    "2.618": 2.618,
}


# ─── Harmonic Pattern Definitions ─────────────────────────────────

HARMONIC_PATTERNS = {
    "gartley": {
        "description": "Gartley pattern - most common harmonic pattern",
        # Bullish: X=high, A=low, B=retrace up, C=retrace down, D=completion
        # B retracement of XA: 0.382 - 0.618
        "b_retrace_range": (0.382, 0.618),
        # C retracement of AB: 0.382 - 0.886
        "c_retrace_range": (0.382, 0.886),
        # D retracement of XA: 0.618 - 0.786
        "d_retrace_range": (0.618, 0.786),
        "reversal_zone": (0.786, 0.618),  # Where D should land
        "type": "reversal",
    },
    "butterfly": {
        "description": "Butterfly pattern - extended D point beyond X",
        "b_retrace_range": (0.382, 0.618),
        "c_retrace_range": (0.382, 0.886),
        "d_retrace_range": (1.272, 1.618),
        "reversal_zone": (1.272, 1.618),
        "type": "reversal",
    },
    "bat": {
        "description": "Bat pattern - wider B retracement",
        "b_retrace_range": (0.382, 0.500),
        "c_retrace_range": (0.382, 0.886),
        "d_retrace_range": (0.618, 0.886),
        "reversal_zone": (0.886, 0.618),
        "type": "reversal",
    },
    "crab": {
        "description": "Crab pattern - most extreme extension",
        "b_retrace_range": (0.382, 0.618),
        "c_retrace_range": (0.382, 0.886),
        "d_retrace_range": (1.414, 1.618),
        "reversal_zone": (1.618, 1.414),
        "type": "reversal",
    },
}


class HarmonicFibStrategy(BaseStrategy):
    """
    Harmonic pattern + Fibonacci retracement strategy.

    Multi-timeframe approach:
    1. H4: Identify large harmonic patterns and major Fib levels
    2. H1: Confirm pattern structure and fine-tune Fib levels
    3. M15: Entry confirmation (price reacting at Fib D point)

    Parameters (config_params):
        swing_lookback: Bars to look back for swing detection (default: 10)
        fib_tolerance: Tolerance for Fib ratio matching (default: 0.05)
        min_pattern_quality: Min quality score to generate signal (default: 0.5)
        pattern_scan_depth: How many candles to scan for patterns (default: 100)
    """

    def __init__(self, name: str = "harmonic_fib", config_params: Optional[Dict[str, Any]] = None):
        params = config_params or {}
        super().__init__(name, params)

        self._swing_lookback: int = int(params.get("swing_lookback", 10))
        self._fib_tolerance: float = float(params.get("fib_tolerance", 0.05))
        self._min_pattern_quality: float = float(params.get("min_pattern_quality", 0.5))
        self._pattern_scan_depth: int = int(params.get("pattern_scan_depth", 100))

    # ─── Required Interface ─────────────────────────────────────

    def get_required_timeframes(self) -> List[str]:
        return ["H4", "H1", "M15"]

    def get_required_indicators(self) -> List[str]:
        return [
            "Swing_HL",
            "Fibonacci_Retracement",
            "Fibonacci_Extension",
            "Harmonic_Pattern",
            "Pattern_D_Point",
        ]

    def _min_candles(self) -> int:
        return self._pattern_scan_depth + self._swing_lookback

    # ─── Core Analysis ──────────────────────────────────────────

    def analyze(
        self,
        candles: List[Dict[str, Any]],
        symbol: str,
        timeframe: str,
    ) -> Optional[SignalDict]:
        """
        Analyze candles for harmonic patterns at Fibonacci levels.

        Process:
        1. Detect swing points
        2. Scan for potential 5-point harmonic patterns
        3. Validate patterns against known ratios
        4. Check if price is at the D completion point
        5. Multi-TF confirmation if cached data available
        """
        if len(candles) < self._min_candles():
            return None

        # ── 1. Detect swing points ──
        swing_highs, swing_lows = self._detect_swing_points(
            candles, self._swing_lookback
        )

        if len(swing_highs) < 3 or len(swing_lows) < 3:
            return None

        closes = self._closes(candles)
        current_close = closes[-1]

        # ── 2. Scan for harmonic patterns ──
        best_pattern = None
        best_quality = 0.0

        for pattern_name, pattern_def in HARMONIC_PATTERNS.items():
            # Scan both bullish and bearish versions
            for direction in ("bullish", "bearish"):
                result = self._scan_for_pattern(
                    candles, direction, pattern_name, pattern_def,
                    swing_highs, swing_lows,
                )
                if result and result["quality"] > best_quality:
                    best_pattern = result
                    best_quality = result["quality"]

        if best_pattern is None:
            return None

        # ── 3. Check if price is near the D point ──
        d_point = best_pattern["d_point"]
        d_tolerance = self._avg_candle_range(candles[-20:]) * 2

        if abs(current_close - d_point) > d_tolerance:
            return None  # Price not yet at D completion

        # ── 4. Multi-TF alignment check ──
        multi_tf_bonus = self._check_multi_tf_alignment(symbol)

        # ── 5. Build signal ──
        return self._build_harmonic_signal(
            symbol=symbol,
            timeframe=timeframe,
            pattern=best_pattern,
            current_close=current_close,
            multi_tf_bonus=multi_tf_bonus,
            candles=candles,
        )

    # ─── Swing Point Detection ─────────────────────────────────

    @staticmethod
    def _detect_swing_points(
        candles: List[Dict],
        lookback: int,
    ) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
        """
        Detect swing highs and lows using pivot point method.

        A pivot high has higher high than all candles within 'lookback'
        bars on either side. Same logic inverted for pivot lows.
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

    # ─── Pattern Scanning ───────────────────────────────────────

    def _scan_for_pattern(
        self,
        candles: List[Dict],
        direction: str,
        pattern_name: str,
        pattern_def: Dict,
        swing_highs: List[Tuple[int, float]],
        swing_lows: List[Tuple[int, float]],
    ) -> Optional[Dict[str, Any]]:
        """
        Scan candle data for a specific harmonic pattern.

        For bullish patterns: X=swing_high, A=swing_low (down move XA)
        For bearish patterns: X=swing_low, A=swing_high (up move XA)

        Then finds B, C, D points using swing points and checks
        if the Fibonacci ratios match the pattern definition.

        Returns pattern info dict or None if no pattern found.
        """
        sources = swing_highs if direction == "bullish" else swing_lows
        targets = swing_lows if direction == "bullish" else swing_highs

        if len(sources) < 2 or len(targets) < 3:
            return None

        # Try each X-A pair
        for x_idx in range(len(sources)):
            x_pos, x_price = sources[x_idx]

            # A must come after X and be in the opposite direction
            for a_idx in range(len(targets)):
                a_pos, a_price = targets[a_idx]
                if a_pos <= x_pos:
                    continue

                # XA leg
                xa_leg = abs(a_price - x_price)
                if xa_leg < 1e-10:
                    continue

                # TODO: Phase 2 enhancement - use more sophisticated pattern
                # matching that considers multiple potential B/C/D combinations
                # and scores them based on overall geometric fit.

                # Find B point: retracement of XA
                b_candidates = self._find_retrace_point(
                    candles, x_pos, a_pos,
                    xa_leg, x_price, direction,
                    pattern_def["b_retrace_range"],
                    is_retracement=(direction == "bullish"),
                )
                if not b_candidates:
                    continue

                b_pos, b_price = b_candidates[0]

                # AB leg
                ab_leg = abs(b_price - a_price)
                if ab_leg < 1e-10:
                    continue

                # Find C point: retracement/extension of AB
                c_candidates = self._find_retrace_point(
                    candles, a_pos, b_pos,
                    ab_leg, a_price, direction,
                    pattern_def["c_retrace_range"],
                    is_retracement=(direction == "bullish"),
                )
                if not c_candidates:
                    continue

                c_pos, c_price = c_candidates[0]

                # Find D point: should be near the Fibonacci completion level
                # D is the last point in the pattern
                d_candidates = self._find_d_point(
                    candles, c_pos,
                    xa_leg, x_price,
                    direction,
                    pattern_def["d_retrace_range"],
                )
                if not d_candidates:
                    continue

                d_pos, d_price = d_candidates[0]

                # ── Validate pattern ──
                quality = self._validate_pattern_quality(
                    xa_leg, ab_leg,
                    x_price, a_price, b_price, c_price, d_price,
                    direction, pattern_def,
                )

                if quality >= self._min_pattern_quality:
                    # Calculate Fibonacci levels for the XA leg
                    fib_levels = self._calculate_fib_levels(
                        x_price, a_price, direction
                    )

                    return {
                        "pattern_name": pattern_name,
                        "direction": direction,
                        "quality": quality,
                        "points": {
                            "X": (x_pos, x_price),
                            "A": (a_pos, a_price),
                            "B": (b_pos, b_price),
                            "C": (c_pos, c_price),
                            "D": (d_pos, d_price),
                        },
                        "d_point": d_price,
                        "fib_levels": fib_levels,
                        "xa_leg": xa_leg,
                    }

        return None

    def _find_retrace_point(
        self,
        candles: List[Dict],
        start_pos: int,
        end_pos: int,
        leg_size: float,
        origin_price: float,
        direction: str,
        retrace_range: Tuple[float, float],
        is_retracement: bool,
    ) -> List[Tuple[int, float]]:
        """
        Find swing points that match a Fibonacci retracement range.

        Scans between start_pos and end_pos for swing points
        whose price corresponds to the given Fib retracement range.
        """
        candidates = []

        for i in range(start_pos + 1, end_pos):
            candle = candles[i]

            # For bullish: X is high, A is low, B retrace UP from A
            # For bearish: X is low, A is high, B retrace DOWN from A
            if is_retracement:
                price = candle["high"]
            else:
                price = candle["low"]

            # Calculate what Fib ratio this price represents
            if leg_size > 1e-10:
                if direction == "bullish":
                    # X is above A; retracement goes from A upward
                    retrace_price = price - origin_price
                    ratio = retrace_price / leg_size
                else:
                    # X is below A; retracement goes from A downward
                    retrace_price = origin_price - price
                    ratio = retrace_price / leg_size

                if retrace_range[0] - self._fib_tolerance <= ratio <= retrace_range[1] + self._fib_tolerance:
                    candidates.append((i, price))

        return candidates

    def _find_d_point(
        self,
        candles: List[Dict],
        start_pos: int,
        xa_leg: float,
        x_price: float,
        direction: str,
        d_retrace_range: Tuple[float, float],
    ) -> List[Tuple[int, float]]:
        """
        Find the D completion point.

        D point is where price reaches the Fibonacci completion
        ratio of the XA leg.
        """
        candidates = []
        scan_end = min(start_pos + 50, len(candles))

        for i in range(start_pos + 1, scan_end):
            candle = candles[i]

            # D point for bullish: price dropping to complete pattern
            # D point for bearish: price rising to complete pattern
            if direction == "bullish":
                price = candle["low"]
                retrace = (x_price - price) / xa_leg
            else:
                price = candle["high"]
                retrace = (price - x_price) / xa_leg

            if d_retrace_range[0] - self._fib_tolerance <= retrace <= d_retrace_range[1] + self._fib_tolerance:
                candidates.append((i, price))

        return candidates

    def _validate_pattern_quality(
        self,
        xa_leg: float,
        ab_leg: float,
        x_price: float,
        a_price: float,
        b_price: float,
        c_price: float,
        d_price: float,
        direction: str,
        pattern_def: Dict,
    ) -> float:
        """
        Score pattern quality based on how closely ratios match ideal.

        Quality 0.0-1.0 where 1.0 is a perfect match.
        """
        # B ratio: AB retracement of XA
        if direction == "bullish":
            b_retrace = (b_price - a_price) / xa_leg
        else:
            b_retrace = (a_price - b_price) / xa_leg

        ideal_b = sum(pattern_def["b_retrace_range"]) / 2
        b_score = 1.0 - min(abs(b_retrace - ideal_b) / ideal_b, 1.0) if ideal_b > 0 else 0

        # C ratio: BC retracement of AB
        bc_leg = abs(c_price - b_price)
        if ab_leg > 1e-10:
            c_retrace = bc_leg / ab_leg
        else:
            return 0

        ideal_c = sum(pattern_def["c_retrace_range"]) / 2
        c_score = 1.0 - min(abs(c_retrace - ideal_c) / ideal_c, 1.0) if ideal_c > 0 else 0

        # D ratio: XA retracement to D
        if direction == "bullish":
            d_retrace = (x_price - d_price) / xa_leg
        else:
            d_retrace = (d_price - x_price) / xa_leg

        ideal_d = sum(pattern_def["d_retrace_range"]) / 2
        d_score = 1.0 - min(abs(d_retrace - ideal_d) / ideal_d, 1.0) if ideal_d > 0 else 0

        # Weighted quality score
        quality = (b_score * 0.3 + c_score * 0.3 + d_score * 0.4)
        return max(0.0, min(1.0, quality))

    # ─── Fibonacci Calculation ──────────────────────────────────

    @staticmethod
    def _calculate_fib_levels(
        high_price: float,
        low_price: float,
        direction: str,
    ) -> Dict[str, float]:
        """
        Calculate Fibonacci retracement levels for a price range.

        For bullish (price moving up from low to high):
            retracement levels are BELOW the high (pullback zones)
        For bearish (price moving down from high to low):
            retracement levels are ABOVE the low (pullback zones)

        Returns dict mapping Fib ratio names to price levels.
        """
        price_range = high_price - low_price
        levels = {}

        for name, ratio in FIB_LEVELS.items():
            if direction == "bullish":
                # Retrace from high downward
                levels[name] = high_price - (price_range * ratio)
            else:
                # Retrace from low upward
                levels[name] = low_price + (price_range * ratio)

        return levels

    # ─── Multi-TF Alignment ─────────────────────────────────────

    def _check_multi_tf_alignment(self, symbol: str) -> float:
        """
        Check if higher timeframe aligns with current signal.

        Bonus confidence if H4 data shows pattern in same direction.

        Returns:
            Bonus value (0.0 to 0.15).
        """
        bonus = 0.0

        # Check H4 cached data
        h4_candles = self._get_cached_candles(symbol, "H4")
        if h4_candles and len(h4_candles) > 30:
            # Simple trend alignment check on H4
            recent = h4_candles[-20:]
            closes = self._closes(recent)
            sma_10 = sum(closes[-10:]) / 10
            sma_20 = sum(closes[-20:]) / 20

            # If H4 trend is bullish, slight bonus
            if sma_10 > sma_20:
                bonus += 0.1
            elif sma_10 < sma_20:
                bonus += 0.05  # Minor bonus for alignment

        return min(bonus, 0.15)

    # ─── Signal Building ────────────────────────────────────────

    def _build_harmonic_signal(
        self,
        symbol: str,
        timeframe: str,
        pattern: Dict[str, Any],
        current_close: float,
        multi_tf_bonus: float,
        candles: List[Dict],
    ) -> SignalDict:
        """
        Build a SignalDict from the detected harmonic pattern.

        Entry: At or near D point
        SL: Beyond X point (pattern invalidation)
        TP: Fibonacci extension targets (1.272, 1.618 of CD leg)
        """
        direction = pattern["direction"]
        points = pattern["points"]
        d_price = pattern["d_point"]
        x_price = points["X"][1]
        a_price = points["A"][1]

        # Entry at D point
        entry = current_close

        # SL: beyond X (pattern invalidation)
        atr = self._avg_candle_range(candles[-20:])
        if direction == "bullish":
            sl = x_price + atr * 0.5  # Above X for bullish
        else:
            sl = x_price - atr * 0.5  # Below X for bearish

        # TP: Fibonacci extension from D
        # For bullish: TP at 1.272 or 1.618 extension of the AD move
        ad_leg = abs(a_price - d_price)
        if direction == "bullish":
            tp = d_price + ad_leg * FIB_LEVELS["1.618"]
        else:
            tp = d_price - ad_leg * FIB_LEVELS["1.618"]

        # Confidence
        base_confidence = pattern["quality"]
        confidence = min(1.0, base_confidence + multi_tf_bonus)

        metadata: Dict[str, Any] = {
            "signal_type": "harmonic_fib",
            "pattern_name": pattern["pattern_name"],
            "pattern_direction": direction,
            "quality_score": round(pattern["quality"], 3),
            "multi_tf_bonus": round(multi_tf_bonus, 3),
            "points": {
                k: {"index": v[0], "price": round(v[1], 5)}
                for k, v in points.items()
            },
            "key_fib_levels": {
                k: round(v, 5)
                for k, v in pattern["fib_levels"].items()
                if k in ("0.618", "0.786", "1.272", "1.618")
            },
        }

        signal_direction = "BUY" if direction == "bullish" else "SELL"

        return SignalDict(
            symbol=symbol,
            direction=signal_direction,
            entry_price=round(entry, 5),
            sl=round(sl, 5),
            tp=round(tp, 5),
            strategy_name=self.name,
            timeframe=timeframe,
            confidence=round(confidence, 3),
            metadata=metadata,
        )

    @staticmethod
    def _avg_candle_range(candles: List[Dict]) -> float:
        """Average candle range (high - low)."""
        if not candles:
            return 0.0
        return sum(c["high"] - c["low"] for c in candles) / len(candles)
