"""
NEXUS AUTO SYSTEM - Mean Reversion Strategy

Identifies overbought/oversold conditions using Bollinger Bands (20, 2)
combined with RSI (14). Generates mean-reversion signals when price
touches the outer bands with RSI confirmation and reversal candle patterns.

This strategy provides REAL, fully implemented BB and RSI calculations
using only standard Python math — no external dependencies.
"""

import math
from typing import Any, Dict, List, Optional, Tuple

from .base_strategy import BaseStrategy, SignalDict


class MeanReversionStrategy(BaseStrategy):
    """
    Mean reversion strategy using Bollinger Bands + RSI.

    Logic:
    1. Calculate Bollinger Bands (20-period SMA, 2 standard deviations)
    2. Calculate RSI (14-period)
    3. BUY signal: price at/below lower BB + RSI < 30 + reversal candle
    4. SELL signal: price at/above upper BB + RSI > 70 + reversal candle
    5. SL beyond the BB, TP at middle band or opposite band

    Parameters (config_params):
        bb_period: Bollinger Bands SMA period (default: 20)
        bb_std_dev: Number of standard deviations (default: 2.0)
        rsi_period: RSI calculation period (default: 14)
        rsi_oversold: RSI oversold threshold (default: 30)
        rsi_overbought: RSI overbought threshold (default: 70)
        bb_buffer_pct: How close price must be to BB (0-1, default: 0.01)
    """

    def __init__(self, name: str = "mean_reversion", config_params: Optional[Dict[str, Any]] = None):
        params = config_params or {}
        super().__init__(name, params)

        # Bollinger Bands parameters
        self._bb_period: int = int(params.get("bb_period", 20))
        self._bb_std_dev: float = float(params.get("bb_std_dev", 2.0))

        # RSI parameters
        self._rsi_period: int = int(params.get("rsi_period", 14))
        self._rsi_oversold: float = float(params.get("rsi_oversold", 30))
        self._rsi_overbought: float = float(params.get("rsi_overbought", 70))

        # Proximity threshold (fraction of BB width)
        self._bb_buffer_pct: float = float(params.get("bb_buffer_pct", 0.01))

    # ─── Required Interface ─────────────────────────────────────

    def get_required_timeframes(self) -> List[str]:
        return ["H1", "M15"]

    def get_required_indicators(self) -> List[str]:
        return [
            f"BB_{self._bb_period}_{self._bb_std_dev}",
            f"RSI_{self._rsi_period}",
            "Reversal_Candle",
        ]

    def _min_candles(self) -> int:
        return max(self._bb_period + 1, self._rsi_period + 1) + 5

    # ─── Core Analysis ──────────────────────────────────────────

    def analyze(
        self,
        candles: List[Dict[str, Any]],
        symbol: str,
        timeframe: str,
    ) -> Optional[SignalDict]:
        """
        Analyze candle data for mean-reversion signals.

        Returns SignalDict on BUY/SELL conditions or None.
        """
        if len(candles) < self._min_candles():
            return None

        closes = self._closes(candles)
        highs = self._highs(candles)
        lows = self._lows(candles)

        # ── Calculate Bollinger Bands ──
        sma, upper_bb, lower_bb = self._calculate_bollinger_bands(
            closes, self._bb_period, self._bb_std_dev
        )

        if sma is None:
            return None

        # ── Calculate RSI ──
        rsi_values = self._calculate_rsi(closes, self._rsi_period)
        if not rsi_values:
            return None
        current_rsi = rsi_values[-1]

        # ── Current price ──
        current_close = closes[-1]
        current_candle = candles[-1]

        # ── Calculate BB width for buffer ──
        bb_width = upper_bb - lower_bb
        bb_buffer = bb_width * self._bb_buffer_pct

        # ── Detect reversal candle pattern ──
        is_bullish_reversal = self._is_bullish_reversal(current_candle, candles)
        is_bearish_reversal = self._is_bearish_reversal(current_candle, candles)

        # ── BUY Signal: price at/below lower BB + oversold RSI ──
        if (current_close <= lower_bb + bb_buffer
                and current_rsi < self._rsi_oversold):

            # Reversal candle confirmation (boosts confidence)
            reversal_confirmed = is_bullish_reversal

            # Calculate SL/TP
            sl = current_close - bb_width * 0.5   # Below lower BB
            tp = sma                                  # Middle band (mean)

            # Confidence: more extreme RSI = higher confidence
            rsi_score = max(0, (self._rsi_oversold - current_rsi)) / self._rsi_oversold
            proximity_score = max(0, (lower_bb + bb_buffer - current_close)) / max(bb_width, 1e-10)
            reversal_bonus = 0.2 if reversal_confirmed else 0.0
            confidence = min(1.0, rsi_score * 0.4 + proximity_score * 0.4 + reversal_bonus)

            if confidence < 0.2:
                return None

            return SignalDict(
                symbol=symbol,
                direction="BUY",
                entry_price=current_close,
                sl=round(sl, 5),
                tp=round(tp, 5),
                strategy_name=self.name,
                timeframe=timeframe,
                confidence=round(confidence, 3),
                metadata={
                    "rsi": round(current_rsi, 2),
                    "bb_upper": round(upper_bb, 5),
                    "bb_middle": round(sma, 5),
                    "bb_lower": round(lower_bb, 5),
                    "bb_width": round(bb_width, 5),
                    "reversal_confirmed": reversal_confirmed,
                    "signal_type": "mean_reversion_buy",
                },
            )

        # ── SELL Signal: price at/above upper BB + overbought RSI ──
        if (current_close >= upper_bb - bb_buffer
                and current_rsi > self._rsi_overbought):

            # Reversal candle confirmation
            reversal_confirmed = is_bearish_reversal

            # Calculate SL/TP
            sl = current_close + bb_width * 0.5   # Above upper BB
            tp = sma                                  # Middle band (mean)

            # Confidence
            rsi_score = max(0, (current_rsi - self._rsi_overbought)) / (100 - self._rsi_overbought)
            proximity_score = max(0, (current_close - upper_bb + bb_buffer)) / max(bb_width, 1e-10)
            reversal_bonus = 0.2 if reversal_confirmed else 0.0
            confidence = min(1.0, rsi_score * 0.4 + proximity_score * 0.4 + reversal_bonus)

            if confidence < 0.2:
                return None

            return SignalDict(
                symbol=symbol,
                direction="SELL",
                entry_price=current_close,
                sl=round(sl, 5),
                tp=round(tp, 5),
                strategy_name=self.name,
                timeframe=timeframe,
                confidence=round(confidence, 3),
                metadata={
                    "rsi": round(current_rsi, 2),
                    "bb_upper": round(upper_bb, 5),
                    "bb_middle": round(sma, 5),
                    "bb_lower": round(lower_bb, 5),
                    "bb_width": round(bb_width, 5),
                    "reversal_confirmed": reversal_confirmed,
                    "signal_type": "mean_reversion_sell",
                },
            )

        return None

    # ─── Bollinger Bands Calculation ───────────────────────────

    @staticmethod
    def _calculate_bollinger_bands(
        closes: List[float],
        period: int,
        num_std: float,
    ) -> Tuple[Optional[float], float, float]:
        """
        Calculate Bollinger Bands for the most recent complete period.

        Args:
            closes: List of closing prices.
            period: SMA period (e.g. 20).
            num_std: Number of standard deviations (e.g. 2.0).

        Returns:
            Tuple of (middle_band, upper_band, lower_band).
            Returns (None, 0, 0) if insufficient data.
        """
        if len(closes) < period:
            return None, 0.0, 0.0

        # Use the last 'period' closes for the current SMA
        window = closes[-period:]
        sma = sum(window) / period

        # Standard deviation
        variance = sum((x - sma) ** 2 for x in window) / period
        std_dev = math.sqrt(variance)

        upper = sma + (num_std * std_dev)
        lower = sma - (num_std * std_dev)

        return sma, upper, lower

    # ─── RSI Calculation ───────────────────────────────────────

    @staticmethod
    def _calculate_rsi(closes: List[float], period: int) -> List[float]:
        """
        Calculate RSI using the Wilder smoothing method.

        Args:
            closes: List of closing prices.
            period: RSI period (typically 14).

        Returns:
            List of RSI values (same length as input, first 'period'
            values are None/0 since they need a lookback).
        """
        if len(closes) < period + 1:
            return []

        # Calculate price changes
        deltas = []
        for i in range(1, len(closes)):
            deltas.append(closes[i] - closes[i - 1])

        rsi_values = [0.0] * (period)  # Pad with zeros for lookback period

        # Initial average gain/loss over first 'period' changes
        gains = []
        losses = []
        for i in range(period):
            if deltas[i] > 0:
                gains.append(deltas[i])
                losses.append(0.0)
            else:
                gains.append(0.0)
                losses.append(abs(deltas[i]))

        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period

        if avg_loss == 0:
            rsi_values.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_values.append(100.0 - (100.0 / (1.0 + rs)))

        # Wilder smoothing for subsequent values
        for i in range(period, len(deltas)):
            gain = deltas[i] if deltas[i] > 0 else 0.0
            loss = abs(deltas[i]) if deltas[i] < 0 else 0.0

            avg_gain = (avg_gain * (period - 1) + gain) / period
            avg_loss = (avg_loss * (period - 1) + loss) / period

            if avg_loss == 0:
                rsi_values.append(100.0)
            else:
                rs = avg_gain / avg_loss
                rsi_values.append(100.0 - (100.0 / (1.0 + rs)))

        return rsi_values

    # ─── Reversal Candle Detection ──────────────────────────────

    @staticmethod
    def _is_bullish_reversal(candle: Dict, candles: List[Dict]) -> bool:
        """
        Detect bullish reversal candle patterns.

        Patterns:
        - Hammer: small body at top, long lower wick (2x body)
        - Bullish engulfing: current candle body engulfs previous bearish body
        - Morning star-like: small body after a large bearish candle
        """
        o, h, l, c = candle["open"], candle["high"], candle["low"], candle["close"]
        body = abs(c - o)
        total_range = h - l

        if total_range < 1e-10:
            return False

        # Hammer pattern: lower wick >= 2x body, upper wick < body
        lower_wick = min(o, c) - l
        upper_wick = h - max(o, c)
        is_hammer = (
            body < total_range * 0.4
            and lower_wick >= body * 2.0
            and upper_wick < body * 1.0
            and c > o  # Bullish close
        )

        # Bullish engulfing
        is_engulfing = False
        if len(candles) >= 2:
            prev = candles[-2]
            prev_body_top = max(prev["open"], prev["close"])
            prev_body_bottom = min(prev["open"], prev["close"])
            is_engulfing = (
                prev["close"] < prev["open"]  # Previous was bearish
                and c > o                      # Current is bullish
                and c >= prev_body_top         # Close engulfs previous top
                and o <= prev_body_bottom       # Open engulfs previous bottom
            )

        return is_hammer or is_engulfing

    @staticmethod
    def _is_bearish_reversal(candle: Dict, candles: List[Dict]) -> bool:
        """
        Detect bearish reversal candle patterns.

        Patterns:
        - Shooting star: small body at bottom, long upper wick (2x body)
        - Bearish engulfing: current candle body engulfs previous bullish body
        """
        o, h, l, c = candle["open"], candle["high"], candle["low"], candle["close"]
        body = abs(c - o)
        total_range = h - l

        if total_range < 1e-10:
            return False

        # Shooting star: upper wick >= 2x body, lower wick < body
        upper_wick = h - max(o, c)
        lower_wick = min(o, c) - l
        is_shooting_star = (
            body < total_range * 0.4
            and upper_wick >= body * 2.0
            and lower_wick < body * 1.0
            and c < o  # Bearish close
        )

        # Bearish engulfing
        is_engulfing = False
        if len(candles) >= 2:
            prev = candles[-2]
            prev_body_top = max(prev["open"], prev["close"])
            prev_body_bottom = min(prev["open"], prev["close"])
            is_engulfing = (
                prev["close"] > prev["open"]  # Previous was bullish
                and c < o                      # Current is bearish
                and c <= prev_body_bottom       # Close engulfs previous bottom
                and o >= prev_body_top          # Open engulfs previous top
            )

        return is_shooting_star or is_engulfing
