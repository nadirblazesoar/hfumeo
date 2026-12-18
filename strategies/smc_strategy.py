"""
NEXUS AUTO SYSTEM - Smart Money Concepts (SMC) Strategy

Implements ICT-style Smart Money Concepts including:
- Order Blocks (OB): The last opposing candle before a significant move
- Fair Value Gaps (FVG): 3-candle imbalance patterns
- Break of Structure (BOS): Price breaking previous swing highs/lows
- Change of Character (CHOCH): First structural break against the trend

Entry signals are generated when multiple SMC concepts align:
OB + FVG + BOS/CHOCH confluence produces the strongest signals.
"""

from typing import Any, Dict, List, Optional, Tuple

from .base_strategy import BaseStrategy, SignalDict


class SMCStrategy(BaseStrategy):
    """
    Smart Money Concepts strategy.

    Analyzes market structure for institutional order flow footprints:
    1. Identify Order Blocks (last bearish candle before bullish move)
    2. Identify Fair Value Gaps (3-candle imbalance)
    3. Detect Break of Structure / Change of Character
    4. Entry at order block with FVG confirmation + BOS/CHOCH

    Parameters (config_params):
        ob_min_candles: Min candles to scan for order blocks (default: 5)
        fvg_min_gap_pct: Minimum gap % for FVG detection (default: 0.1)
        swing_lookback: Bars to look back for swing detection (default: 10)
        structure_lookback: Bars to look for structure (default: 20)
    """

    def __init__(self, name: str = "smc", config_params: Optional[Dict[str, Any]] = None):
        params = config_params or {}
        super().__init__(name, params)

        self._ob_min_candles: int = int(params.get("ob_min_candles", 5))
        self._fvg_min_gap_pct: float = float(params.get("fvg_min_gap_pct", 0.1))
        self._swing_lookback: int = int(params.get("swing_lookback", 10))
        self._structure_lookback: int = int(params.get("structure_lookback", 20))

    # ─── Required Interface ─────────────────────────────────────

    def get_required_timeframes(self) -> List[str]:
        return ["H4", "H1", "M15"]

    def get_required_indicators(self) -> List[str]:
        return ["Order_Block", "FVG", "BOS", "CHOCH", "Swing_HL", "Structure"]

    def _min_candles(self) -> int:
        return self._structure_lookback + 10

    # ─── Core Analysis ──────────────────────────────────────────

    def analyze(
        self,
        candles: List[Dict[str, Any]],
        symbol: str,
        timeframe: str,
    ) -> Optional[SignalDict]:
        """
        Analyze candles for Smart Money Concepts signals.

        Looks for confluence between OB, FVG, and BOS/CHOCH.
        """
        if len(candles) < self._min_candles():
            return None

        closes = self._closes(candles)
        current_close = closes[-1]
        current_candle = candles[-1]

        # ── 1. Detect Swing Points ──
        swing_highs, swing_lows = self._detect_swing_points(candles, self._swing_lookback)

        # ── 2. Identify Order Blocks ──
        bullish_obs, bearish_obs = self._find_order_blocks(
            candles, self._ob_min_candles
        )

        # ── 3. Detect Fair Value Gaps ──
        bullish_fvgs, bearish_fvgs = self._find_fair_value_gaps(
            candles, self._fvg_min_gap_pct
        )

        # ── 4. Detect BOS / CHOCH ──
        structure = self._detect_structure_break(candles, swing_highs, swing_lows)

        # ── 5. Evaluate confluence ──
        return self._evaluate_confluence(
            candles, symbol, timeframe,
            bullish_obs, bearish_obs,
            bullish_fvgs, bearish_fvgs,
            structure, swing_highs, swing_lows,
        )

    # ─── Swing Point Detection ─────────────────────────────────

    @staticmethod
    def _detect_swing_points(
        candles: List[Dict],
        lookback: int,
    ) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
        """
        Identify swing highs and swing lows using pivot detection.

        A swing high: candle whose high is higher than 'lookback' candles
        on each side.
        A swing low: candle whose low is lower than 'lookback' candles
        on each side.

        Returns:
            (swing_highs, swing_lows) where each is a list of
            (index, price) tuples.
        """
        n = len(candles)
        swing_highs = []
        swing_lows = []

        # Need at least lookback+1+lookback candles for middle detection
        start = lookback
        end = n - lookback

        for i in range(start, end):
            high = candles[i]["high"]
            low = candles[i]["low"]

            is_swing_high = True
            is_swing_low = True

            for j in range(i - lookback, i + lookback + 1):
                if j == i:
                    continue
                if candles[j]["high"] >= high:
                    is_swing_high = False
                if candles[j]["low"] <= low:
                    is_swing_low = False
                if not is_swing_high and not is_swing_low:
                    break

            if is_swing_high:
                swing_highs.append((i, high))
            if is_swing_low:
                swing_lows.append((i, low))

        return swing_highs, swing_lows

    # ─── Order Block Detection ─────────────────────────────────

    def _find_order_blocks(
        self,
        candles: List[Dict],
        min_move_candles: int,
    ) -> Tuple[List[Dict], List[Dict]]:
        """
        Find Order Blocks: the last opposing candle before a
        significant move.

        Bullish OB: Last bearish candle before a strong bullish move
        (series of bullish candles exceeding min_move_candles).
        Bearish OB: Last bullish candle before a strong bearish move.

        Returns:
            (bullish_obs, bearish_obs) where each OB dict has:
            'index', 'open', 'high', 'low', 'close', 'type'
        """
        bullish_obs = []
        bearish_obs = []

        n = len(candles)
        # Scan from oldest to recent
        for i in range(1, n - min_move_candles):
            candle = candles[i]
            prev_candle = candles[i - 1]

            # ── Bullish OB detection ──
            # Current candle is bearish, next candles are bullish
            if candle["close"] < candle["open"]:  # Current is bearish
                # Check if next min_move_candles are strongly bullish
                bullish_count = 0
                strong_move = False
                move_low = candle["low"]
                move_high = candle["high"]

                for j in range(i + 1, min(i + 1 + min_move_candles, n)):
                    if candles[j]["close"] > candles[j]["open"]:
                        bullish_count += 1
                    move_low = min(move_low, candles[j]["low"])
                    move_high = max(move_high, candles[j]["high"])

                # If most of the next candles are bullish and price moved up
                if bullish_count >= min_move_candles * 0.6:
                    move_size = move_high - move_low
                    candle_range = candle["high"] - candle["low"]
                    avg_range = self._avg_candle_range(candles[max(0, i - 10):i])

                    if candle_range > avg_range * 0.5 and move_size > avg_range * 2:
                        bullish_obs.append({
                            "index": i,
                            "open": candle["open"],
                            "high": candle["high"],
                            "low": candle["low"],
                            "close": candle["close"],
                            "type": "bullish_ob",
                            "move_size": move_size,
                        })

            # ── Bearish OB detection ──
            if candle["close"] > candle["open"]:  # Current is bullish
                bearish_count = 0
                strong_move = False
                move_low = candle["low"]
                move_high = candle["high"]

                for j in range(i + 1, min(i + 1 + min_move_candles, n)):
                    if candles[j]["close"] < candles[j]["open"]:
                        bearish_count += 1
                    move_low = min(move_low, candles[j]["low"])
                    move_high = max(move_high, candles[j]["high"])

                if bearish_count >= min_move_candles * 0.6:
                    move_size = move_high - move_low
                    candle_range = candle["high"] - candle["low"]
                    avg_range = self._avg_candle_range(candles[max(0, i - 10):i])

                    if candle_range > avg_range * 0.5 and move_size > avg_range * 2:
                        bearish_obs.append({
                            "index": i,
                            "open": candle["open"],
                            "high": candle["high"],
                            "low": candle["low"],
                            "close": candle["close"],
                            "type": "bearish_ob",
                            "move_size": move_size,
                        })

        return bullish_obs, bearish_obs

    # ─── Fair Value Gap Detection ────────────────────────────────

    def _find_fair_value_gaps(
        self,
        candles: List[Dict],
        min_gap_pct: float,
    ) -> Tuple[List[Dict], List[Dict]]:
        """
        Find Fair Value Gaps (FVG): 3-candle imbalance patterns.

        Bullish FVG: candle[i-1].high < candle[i+1].low
            (gap between candle 1's high and candle 3's low)
        Bearish FVG: candle[i-1].low > candle[i+1].high
            (gap between candle 1's low and candle 3's high)

        The 'middle' candle (candle[i]) is the large candle causing
        the gap. FVG zone is between candle[i-1] and candle[i+1].

        Returns:
            (bullish_fvgs, bearish_fvgs) each with 'top', 'bottom', 'index'
        """
        bullish_fvgs = []
        bearish_fvgs = []

        for i in range(1, len(candles) - 1):
            c_prev = candles[i - 1]
            c_next = candles[i + 1]

            # Price range for gap percentage calculation
            price_range = max(c_prev["high"], c_next["high"]) - min(c_prev["low"], c_next["low"])

            # ── Bullish FVG: candle[-1] high < candle[+1] low ──
            gap = c_next["low"] - c_prev["high"]
            gap_pct = (gap / price_range * 100) if price_range > 0 else 0

            if gap > 0 and gap_pct >= min_gap_pct:
                bullish_fvgs.append({
                    "index": i,
                    "top": c_next["low"],       # Top of the FVG
                    "bottom": c_prev["high"],   # Bottom of the FVG
                    "gap_size": gap,
                    "gap_pct": gap_pct,
                })

            # ── Bearish FVG: candle[-1] low > candle[+1] high ──
            gap = c_prev["low"] - c_next["high"]
            gap_pct = (gap / price_range * 100) if price_range > 0 else 0

            if gap > 0 and gap_pct >= min_gap_pct:
                bearish_fvgs.append({
                    "index": i,
                    "top": c_prev["low"],        # Top of the FVG
                    "bottom": c_next["high"],    # Bottom of the FVG
                    "gap_size": gap,
                    "gap_pct": gap_pct,
                })

        return bullish_fvgs, bearish_fvgs

    # ─── Structure Break Detection ─────────────────────────────

    def _detect_structure_break(
        self,
        candles: List[Dict],
        swing_highs: List[Tuple[int, float]],
        swing_lows: List[Tuple[int, float]],
    ) -> Dict[str, Any]:
        """
        Detect Break of Structure (BOS) and Change of Character (CHOCH).

        BOS: Price breaks a swing high in an uptrend, or swing low
            in a downtrend (continuation).
        CHOCH: Price breaks a swing high in a downtrend, or swing low
               in an uptrend (reversal — first structural break).

        Returns dict with 'bos', 'choch' entries, each containing
        direction and level info.
        """
        n = len(candles)
        closes = self._closes(candles)

        # Determine current trend via last few swing points
        trend = self._determine_trend(swing_highs, swing_lows, n)

        latest_close = closes[-1]
        result: Dict[str, Any] = {"bos": None, "choch": None, "trend": trend}

        # Check if current price broke any recent swing level
        for idx, price in reversed(swing_highs):
            if idx >= n - 3:  # Only recent swings (within last 3 candles)
                if latest_close > price:
                    if trend == "up":
                        result["bos"] = {
                            "type": "BOS",
                            "direction": "bullish",
                            "level": price,
                            "swing_index": idx,
                        }
                    else:
                        result["choch"] = {
                            "type": "CHOCH",
                            "direction": "bullish",
                            "level": price,
                            "swing_index": idx,
                        }
                    break

        for idx, price in reversed(swing_lows):
            if idx >= n - 3:
                if latest_close < price:
                    if trend == "down":
                        result["bos"] = {
                            "type": "BOS",
                            "direction": "bearish",
                            "level": price,
                            "swing_index": idx,
                        }
                    else:
                        result["choch"] = {
                            "type": "CHOCH",
                            "direction": "bearish",
                            "level": price,
                            "swing_index": idx,
                        }
                    break

        return result

    # ─── Confluence Evaluation ───────────────────────────────────

    def _evaluate_confluence(
        self,
        candles: List[Dict],
        symbol: str,
        timeframe: str,
        bullish_obs: List[Dict],
        bearish_obs: List[Dict],
        bullish_fvgs: List[Dict],
        bearish_fvgs: List[Dict],
        structure: Dict[str, Any],
        swing_highs: List[Tuple[int, float]],
        swing_lows: List[Tuple[int, float]],
    ) -> Optional[SignalDict]:
        """
        Evaluate confluence of SMC concepts to generate signals.

        Scoring:
        - Price at OB: +30 points
        - FVG present in same zone: +25 points
        - BOS or CHOCH present: +25 points
        - Trend alignment: +20 points
        - Total possible: 100 points -> confidence

        Returns signal when confidence >= 0.4
        """
        current_close = candles[-1]["close"]
        avg_range = self._avg_candle_range(candles[-20:])

        # ── Evaluate BUY confluence ──
        buy_score, buy_ob, buy_fvg, buy_level = self._score_direction(
            direction="BUY",
            current_close=current_close,
            avg_range=avg_range,
            order_blocks=bullish_obs,
            fvgs=bullish_fvgs,
            structure=structure,
            swing_levels=swing_lows,
        )

        # ── Evaluate SELL confluence ──
        sell_score, sell_ob, sell_fvg, sell_level = self._score_direction(
            direction="SELL",
            current_close=current_close,
            avg_range=avg_range,
            order_blocks=bearish_obs,
            fvgs=bearish_fvgs,
            structure=structure,
            swing_levels=swing_highs,
        )

        # Choose the stronger direction
        if buy_score > sell_score and buy_score >= 40:
            return self._build_signal(
                symbol=symbol,
                timeframe=timeframe,
                direction="BUY",
                current_close=current_close,
                score=buy_score,
                order_block=buy_ob,
                fvg=buy_fvg,
                structure=structure,
                avg_range=avg_range,
            )

        if sell_score > buy_score and sell_score >= 40:
            return self._build_signal(
                symbol=symbol,
                timeframe=timeframe,
                direction="SELL",
                current_close=current_close,
                score=sell_score,
                order_block=sell_ob,
                fvg=sell_fvg,
                structure=structure,
                avg_range=avg_range,
            )

        return None

    def _score_direction(
        self,
        direction: str,
        current_close: float,
        avg_range: float,
        order_blocks: List[Dict],
        fvgs: List[Dict],
        structure: Dict[str, Any],
        swing_levels: List[Tuple[int, float]],
    ) -> Tuple[float, Optional[Dict], Optional[Dict], float]:
        """
        Score confluence for a specific direction.

        Returns:
            (score, best_ob, best_fvg, entry_level)
        """
        score = 0.0
        best_ob = None
        best_fvg = None
        entry_level = current_close

        # ── Order Block proximity (30 points max) ──
        for ob in reversed(order_blocks):
            ob_top = ob["high"]
            ob_bottom = ob["low"]

            if direction == "BUY" and ob_bottom <= current_close <= ob_top * 1.005:
                proximity = 1.0 - abs(current_close - (ob_top + ob_bottom) / 2) / max(ob_top - ob_bottom, 1e-10)
                score += 20 + proximity * 10
                best_ob = ob
                entry_level = ob_top  # Enter at top of OB
                break
            elif direction == "SELL" and ob_bottom * 0.995 <= current_close <= ob_top:
                proximity = 1.0 - abs(current_close - (ob_top + ob_bottom) / 2) / max(ob_top - ob_bottom, 1e-10)
                score += 20 + proximity * 10
                best_ob = ob
                entry_level = ob_bottom  # Enter at bottom of OB
                break

        # ── Fair Value Gap presence (25 points max) ──
        for fvg in reversed(fvgs):
            fvg_top = fvg["top"]
            fvg_bottom = fvg["bottom"]

            if direction == "BUY" and fvg_bottom <= current_close <= fvg_top:
                score += 25
                best_fvg = fvg
                break
            elif direction == "SELL" and fvg_bottom <= current_close <= fvg_top:
                score += 25
                best_fvg = fvg
                break

        # ── BOS / CHOCH (25 points max) ──
        bos = structure.get("bos")
        choch = structure.get("choch")
        if bos and (
            (direction == "BUY" and bos["direction"] == "bullish")
            or (direction == "SELL" and bos["direction"] == "bearish")
        ):
            score += 25
        if choch and (
            (direction == "BUY" and choch["direction"] == "bullish")
            or (direction == "SELL" and choch["direction"] == "bearish")
        ):
            score += 20  # CHOCH slightly less than BOS (it's first break)

        # ── Trend alignment (20 points max) ──
        trend = structure.get("trend", "")
        if direction == "BUY" and trend == "up":
            score += 20
        elif direction == "SELL" and trend == "down":
            score += 20

        return score, best_ob, best_fvg, entry_level

    def _build_signal(
        self,
        symbol: str,
        timeframe: str,
        direction: str,
        current_close: float,
        score: float,
        order_block: Optional[Dict],
        fvg: Optional[Dict],
        structure: Dict[str, Any],
        avg_range: float,
    ) -> SignalDict:
        """Build a SignalDict from the confluence analysis."""
        confidence = min(1.0, score / 100.0)

        # Entry at current price
        entry = current_close

        # SL: beyond the order block (or ATR-based if no OB)
        if order_block:
            if direction == "BUY":
                sl = order_block["low"] - avg_range * 0.5
            else:
                sl = order_block["high"] + avg_range * 0.5
        else:
            if direction == "BUY":
                sl = current_close - avg_range * 1.5
            else:
                sl = current_close + avg_range * 1.5

        # TP: based on FVG target or structure level
        if fvg:
            if direction == "BUY":
                tp = fvg["top"] + (fvg["top"] - fvg["bottom"])  # Double the FVG
            else:
                tp = fvg["bottom"] - (fvg["top"] - fvg["bottom"])
        else:
            # Default: 2R
            risk = abs(entry - sl)
            if direction == "BUY":
                tp = entry + risk * 2.0
            else:
                tp = entry - risk * 2.0

        metadata: Dict[str, Any] = {
            "signal_type": "smc",
            "confluences": [],
            "trend": structure.get("trend", "unknown"),
        }

        if order_block:
            metadata["confluences"].append("OB")
            metadata["ob_index"] = order_block["index"]
            metadata["ob_zone"] = [order_block["low"], order_block["high"]]
        if fvg:
            metadata["confluences"].append("FVG")
            metadata["fvg_index"] = fvg["index"]
            metadata["fvg_zone"] = [fvg["bottom"], fvg["top"]]
        if structure.get("bos"):
            metadata["confluences"].append("BOS")
        if structure.get("choch"):
            metadata["confluences"].append("CHOCH")

        return SignalDict(
            symbol=symbol,
            direction=direction,
            entry_price=round(entry, 5),
            sl=round(sl, 5),
            tp=round(tp, 5),
            strategy_name=self.name,
            timeframe=timeframe,
            confidence=round(confidence, 3),
            metadata=metadata,
        )

    # ─── Helper: Trend Determination ────────────────────────────

    @staticmethod
    def _determine_trend(
        swing_highs: List[Tuple[int, float]],
        swing_lows: List[Tuple[int, float]],
        n: int,
    ) -> str:
        """
        Determine trend from recent swing points.

        Uptrend: higher highs AND higher lows
        Downtrend: lower highs AND lower lows
        Otherwise: ranging
        """
        # Look at last few swings
        recent_sh = [p for idx, p in swing_highs if idx > n - 30][-3:]
        recent_sl = [p for idx, p in swing_lows if idx > n - 30][-3:]

        hh = len(recent_sh) >= 2 and all(recent_sh[i] > recent_sh[i - 1] for i in range(1, len(recent_sh)))
        hl = len(recent_sl) >= 2 and all(recent_sl[i] > recent_sl[i - 1] for i in range(1, len(recent_sl)))
        lh = len(recent_sh) >= 2 and all(recent_sh[i] < recent_sh[i - 1] for i in range(1, len(recent_sh)))
        ll = len(recent_sl) >= 2 and all(recent_sl[i] < recent_sl[i - 1] for i in range(1, len(recent_sl)))

        if hh and hl:
            return "up"
        elif lh and ll:
            return "down"
        return "ranging"

    @staticmethod
    def _avg_candle_range(candles: List[Dict]) -> float:
        """Calculate average candle range (high - low)."""
        if not candles:
            return 0.0
        total = sum(c["high"] - c["low"] for c in candles)
        return total / len(candles)
