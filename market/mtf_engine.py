"""
NEXUS AUTO SYSTEM - Multi-Timeframe Engine

Coordinates analysis across H4 (direction), H1 (setup confirmation),
and M15 (entry precision).  Provides bias, confluence scoring,
and structured data that strategies can consume directly.

Singleton pattern — use :func:`get_mtf_engine`.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from market.data_manager import DataManager, get_data_manager
from market.indicators import (
    atr,
    ema,
    rsi,
    bollinger_bands,
    pivot_points,
    stochastic,
)
from market.market_structure import MarketStructure

logger = logging.getLogger(__name__)


# Default count of candles per timeframe
_DEFAULT_COUNTS = {
    "H4": 50,
    "H1": 100,
    "M15": 200,
    "M5": 200,
    "D1": 30,
}


class MultiTimeframeEngine:
    """
    Multi-Timeframe analysis engine.

    The analysis flow:
    - **H4** sets the directional bias (bullish / bearish / ranging).
    - **H1** confirms the setup (structure, indicators aligned with H4).
    - **M15** provides the precise entry (order blocks, FVGs, key levels).

    All public methods return plain dicts suitable for JSON
    serialisation and strategy consumption.
    """

    _instance: Optional["MultiTimeframeEngine"] = None

    def __new__(cls) -> "MultiTimeframeEngine":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._data: DataManager = get_data_manager()
        self._structure = MarketStructure()
        logger.info("MultiTimeframeEngine initialized")

    # ─── Bias Analysis ────────────────────────────────────────

    def get_bias(self, symbol: str) -> Dict[str, Any]:
        """
        Determine the directional bias across timeframes.

        Returns a dict with:
        - ``h4``: H4 bias dict (trend, swing info)
        - ``h1``: H1 bias dict
        - ``m15``: M15 bias dict
        - ``combined``: { 'bias': 'bullish'|'bearish'|'ranging',
                          'strength': 0-3, 'confidence': 0.0-1.0 }
        """
        h4_candles = self._data.get_candles(symbol, "H4", _DEFAULT_COUNTS["H4"])
        h1_candles = self._data.get_candles(symbol, "H1", _DEFAULT_COUNTS["H1"])
        m15_candles = self._data.get_candles(symbol, "M15", _DEFAULT_COUNTS["M15"])

        h4_trend = self._structure.identify_trend(h4_candles) if h4_candles else "ranging"
        h1_trend = self._structure.identify_trend(h1_candles) if h1_candles else "ranging"
        m15_trend = self._structure.identify_trend(m15_candles) if m15_candles else "ranging"

        h4_bias = self._build_tf_bias(h4_candles, h4_trend)
        h1_bias = self._build_tf_bias(h1_candles, h1_trend)
        m15_bias = self._build_tf_bias(m15_candles, m15_trend)

        combined = self._compute_combined_bias(h4_trend, h1_trend, m15_trend)

        return {
            "h4": h4_bias,
            "h1": h1_bias,
            "m15": m15_bias,
            "combined": combined,
            "symbol": symbol,
        }

    # ─── Multi-TF Alignment ───────────────────────────────────

    def align_timeframes(
        self,
        symbol: str,
        strategy_timeframes: Optional[List[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Run full structure + indicator analysis on each timeframe.

        Args:
            symbol: Trading symbol.
            strategy_timeframes: Timeframes to analyse.
                                 Defaults to ["H4", "H1", "M15"].

        Returns:
            Dict mapping timeframe → analysis dict.
        """
        if strategy_timeframes is None:
            strategy_timeframes = ["H4", "H1", "M15"]

        result: Dict[str, Dict[str, Any]] = {}
        for tf in strategy_timeframes:
            count = _DEFAULT_COUNTS.get(tf.upper(), 100)
            candles = self._data.get_candles(symbol, tf.upper(), count)
            if not candles:
                result[tf] = {"error": "no data"}
                continue
            result[tf] = self._analyse_single_tf(candles, tf.upper())

        return result

    # ─── Confluence Scoring ────────────────────────────────────

    def check_confluence(self, symbol: str) -> Dict[str, Any]:
        """
        Score how well multiple timeframes and indicators align.

        Returns:
            {
                'alignment_score': 0-100,
                'direction': 'bullish' | 'bearish' | 'ranging',
                'details': { ... breakdown ... },
            }
        """
        bias_data = self.get_bias(symbol)
        h4_trend = bias_data["h4"]["trend"]
        h1_trend = bias_data["h1"]["trend"]
        m15_trend = bias_data["m15"]["trend"]
        combined = bias_data["combined"]

        score = 0
        details: Dict[str, Any] = {}

        # --- Trend alignment (max 40 points) ---
        trends = [h4_trend, h1_trend, m15_trend]
        bullish_count = trends.count("bullish")
        bearish_count = trends.count("bearish")

        if bullish_count == 3:
            score += 40
            details["trend_alignment"] = "All timeframes bullish"
        elif bearish_count == 3:
            score += 40
            details["trend_alignment"] = "All timeframes bearish"
        elif bullish_count == 2:
            score += 25
            details["trend_alignment"] = "2 of 3 bullish"
        elif bearish_count == 2:
            score += 25
            details["trend_alignment"] = "2 of 3 bearish"
        else:
            score += 5
            details["trend_alignment"] = "Mixed / ranging"

        # --- Indicator confluence on H1 (max 30 points) ---
        h1_candles = self._data.get_candles(symbol, "H1", _DEFAULT_COUNTS["H1"])
        indicator_score, indicator_details = self._score_indicators(
            h1_candles, combined["bias"]
        )
        score += indicator_score
        details["h1_indicators"] = indicator_details

        # --- Structure confluence on M15 (max 30 points) ---
        m15_candles = self._data.get_candles(symbol, "M15", _DEFAULT_COUNTS["M15"])
        structure_score, structure_details = self._score_structure(
            m15_candles, combined["bias"]
        )
        score += structure_score
        details["m15_structure"] = structure_details

        return {
            "alignment_score": min(score, 100),
            "direction": combined["bias"],
            "strength": combined["strength"],
            "confidence": combined["confidence"],
            "details": details,
            "symbol": symbol,
        }

    # ─── Entry-Timeframe Analysis ─────────────────────────────

    def get_entry_timeframe_analysis(self, symbol: str) -> Dict[str, Any]:
        """
        Produce a detailed M15 analysis for entry decisions.

        Includes:
        - Market structure (trend, BOS, CHoCH, swing points)
        - Key levels (support, resistance, order blocks, FVGs)
        - Selected indicators (EMA 50, RSI, ATR, Bollinger)
        - Session info
        """
        m15 = self._data.get_candles(symbol, "M15", _DEFAULT_COUNTS["M15"])
        if not m15:
            return {"error": "no M15 data", "symbol": symbol}

        trend = self._structure.identify_trend(m15)
        swing_highs = self._structure.find_swing_highs(m15, lookback=5)
        swing_lows = self._structure.find_swing_lows(m15, lookback=5)
        support = self._structure.find_support_levels(m15)
        resistance = self._structure.find_resistance_levels(m15)
        order_blocks = self._structure.find_order_blocks(m15, trend)
        fvgs = self._structure.find_fvg(m15)
        bos = self._structure.detect_bos(m15, trend)
        choch = self._structure.detect_choch(m15, trend)

        # Indicators
        ema20 = ema(m15, 20)
        ema50 = ema(m15, 50)
        rsi_vals = rsi(m15, 14)
        atr_vals = atr(m15, 14)
        upper, middle, lower = bollinger_bands(m15, 20, 2)
        k_vals, d_vals = stochastic(m15, 14, 3)

        current_price = float(m15[-1]["close"])

        return {
            "symbol": symbol,
            "timeframe": "M15",
            "current_price": current_price,
            "structure": {
                "trend": trend,
                "swing_highs": [(i, p) for i, p in swing_highs[-5:]],
                "swing_lows": [(i, p) for i, p in swing_lows[-5:]],
                "bos": bos,
                "choch": choch,
            },
            "key_levels": {
                "support": support[-5:],
                "resistance": resistance[-5:],
                "order_blocks": order_blocks,
                "fvg": fvgs[-5:],
                "pivot_points": pivot_points(m15),
            },
            "indicators": {
                "ema_20": ema20[-1] if ema20 else 0.0,
                "ema_50": ema50[-1] if ema50 else 0.0,
                "rsi": rsi_vals[-1] if rsi_vals else 50.0,
                "atr": atr_vals[-1] if atr_vals else 0.0,
                "bb_upper": upper[-1] if upper else 0.0,
                "bb_middle": middle[-1] if middle else 0.0,
                "bb_lower": lower[-1] if lower else 0.0,
                "stoch_k": k_vals[-1] if k_vals else 50.0,
                "stoch_d": d_vals[-1] if d_vals else 50.0,
            },
            "session": self._data.get_session(),
        }

    # ─── Internal Helpers ─────────────────────────────────────

    def _build_tf_bias(
        self,
        candles: List[Dict],
        trend: str,
    ) -> Dict[str, Any]:
        """Build a single timeframe's bias summary."""
        if not candles:
            return {"trend": "ranging", "price": 0.0, "swing_highs": [], "swing_lows": []}

        swing_h = self._structure.find_swing_highs(candles, lookback=5)
        swing_l = self._structure.find_swing_lows(candles, lookback=5)

        return {
            "trend": trend,
            "price": float(candles[-1]["close"]),
            "swing_highs": [(i, p) for i, p in swing_h[-5:]],
            "swing_lows": [(i, p) for i, p in swing_l[-5:]],
        }

    def _analyse_single_tf(
        self,
        candles: List[Dict],
        timeframe: str,
    ) -> Dict[str, Any]:
        """Full analysis for a single timeframe."""
        trend = self._structure.identify_trend(candles)
        swing_h = self._structure.find_swing_highs(candles, lookback=5)
        swing_l = self._structure.find_swing_lows(candles, lookback=5)
        support = self._structure.find_support_levels(candles)
        resistance = self._structure.find_resistance_levels(candles)
        order_blocks = self._structure.find_order_blocks(candles, trend)
        fvgs = self._structure.find_fvg(candles)
        bos = self._structure.detect_bos(candles, trend)
        choch = self._structure.detect_choch(candles, trend)

        ema20_vals = ema(candles, 20)
        ema50_vals = ema(candles, 50)
        rsi_vals = rsi(candles, 14)
        atr_vals = atr(candles, 14)

        return {
            "timeframe": timeframe,
            "trend": trend,
            "price": float(candles[-1]["close"]),
            "swing_highs": [(i, p) for i, p in swing_h[-5:]],
            "swing_lows": [(i, p) for i, p in swing_l[-5:]],
            "support": support[-5:],
            "resistance": resistance[-5:],
            "order_blocks": order_blocks,
            "fvg": fvgs[-5:],
            "bos": bos,
            "choch": choch,
            "indicators": {
                "ema_20": ema20_vals[-1] if ema20_vals else 0.0,
                "ema_50": ema50_vals[-1] if ema50_vals else 0.0,
                "rsi": rsi_vals[-1] if rsi_vals else 50.0,
                "atr": atr_vals[-1] if atr_vals else 0.0,
            },
        }

    def _score_indicators(
        self,
        candles: List[Dict],
        bias: str,
    ) -> tuple:
        """Score H1 indicator alignment with the bias. Max 30 points."""
        if not candles:
            return 0, {"note": "no data"}

        score = 0
        details: Dict[str, Any] = {}

        rsi_vals = rsi(candles, 14)
        rsi_val = rsi_vals[-1] if rsi_vals else 50.0
        details["rsi"] = round(rsi_val, 1)

        ema20 = ema(candles, 20)
        ema50 = ema(candles, 50)
        price = float(candles[-1]["close"])
        ema20_val = ema20[-1] if ema20 else price
        ema50_val = ema50[-1] if ema50 else price

        details["price_vs_ema20"] = round(price - ema20_val, 5)
        details["price_vs_ema50"] = round(price - ema50_val, 5)
        details["ema20_above_ema50"] = ema20_val > ema50_val

        if bias == "bullish":
            if rsi_val > 40 and rsi_val < 70:
                score += 10
            if price > ema20_val:
                score += 10
            if ema20_val > ema50_val:
                score += 10
        elif bias == "bearish":
            if rsi_val < 60 and rsi_val > 30:
                score += 10
            if price < ema20_val:
                score += 10
            if ema20_val < ema50_val:
                score += 10
        else:
            # Ranging — no strong scoring
            score += 5

        return score, details

    def _score_structure(
        self,
        candles: List[Dict],
        bias: str,
    ) -> tuple:
        """Score M15 structure alignment with the bias. Max 30 points."""
        if not candles:
            return 0, {"note": "no data"}

        score = 0
        details: Dict[str, Any] = {}

        m15_trend = self._structure.identify_trend(candles)
        details["m15_trend"] = m15_trend

        # BOS alignment
        bos = self._structure.detect_bos(candles, m15_trend)
        details["bos_detected"] = bos is not None

        # Order blocks
        obs = self._structure.find_order_blocks(candles, m15_trend)
        details["order_blocks_found"] = len(obs)
        details["ob_types"] = [ob["type"] for ob in obs]

        # FVG alignment
        fvgs = self._structure.find_fvg(candles)
        bullish_fvgs = [f for f in fvgs if f["type"] == "bullish_fvg"]
        bearish_fvgs = [f for f in fvgs if f["type"] == "bearish_fvg"]
        details["bullish_fvg_count"] = len(bullish_fvgs)
        details["bearish_fvg_count"] = len(bearish_fvgs)

        if bias == "bullish":
            if m15_trend == "bullish":
                score += 10
            if bos and bos.get("type") == "bullish_bos":
                score += 10
            if bullish_fvgs:
                score += 10
        elif bias == "bearish":
            if m15_trend == "bearish":
                score += 10
            if bos and bos.get("type") == "bearish_bos":
                score += 10
            if bearish_fvgs:
                score += 10
        else:
            score += 5

        return score, details

    @staticmethod
    def _compute_combined_bias(
        h4: str,
        h1: str,
        m15: str,
    ) -> Dict[str, Any]:
        """
        Combine three timeframe biases into a single verdict.

        Returns dict with 'bias', 'strength' (0-3), 'confidence' (0-1).
        """
        trends = [h4, h1, m15]
        bullish = trends.count("bullish")
        bearish = trends.count("bearish")

        if bullish >= 2 and bullish > bearish:
            bias = "bullish"
        elif bearish >= 2 and bearish > bullish:
            bias = "bearish"
        else:
            bias = "ranging"

        strength = max(bullish, bearish)  # 0, 1, 2, or 3
        confidence = strength / 3.0

        return {
            "bias": bias,
            "strength": strength,
            "confidence": round(confidence, 2),
            "h4": h4,
            "h1": h1,
            "m15": m15,
        }


# ─── Global singleton accessor ────────────────────────────

def get_mtf_engine() -> MultiTimeframeEngine:
    return MultiTimeframeEngine()
