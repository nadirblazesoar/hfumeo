# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Technical Indicators

Pure calculation module — NO side effects.
No logging, no events, no database calls.
All functions accept lists of candle dicts and return lists/tuples of floats.
Candle dicts must contain at minimum: 'close', and depending on the
indicator also 'open', 'high', 'low', 'volume', 'time'.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple


# ─── Helpers ───────────────────────────────────────────────────────


def _closes(candles: List[Dict]) -> List[float]:
    """Extract close prices from candles."""
    return [float(c["close"]) for c in candles]


def _highs(candles: List[Dict]) -> List[float]:
    return [float(c["high"]) for c in candles]


def _lows(candles: List[Dict]) -> List[float]:
    return [float(c["low"]) for c in candles]


def _volumes(candles: List[Dict]) -> List[float]:
    return [float(c.get("volume", 0)) for c in candles]


def _typical_prices(candles: List[Dict]) -> List[float]:
    return [(float(c["high"]) + float(c["low"]) + float(c["close"])) / 3.0 for c in candles]


def _mean(data: List[float]) -> float:
    if not data:
        return 0.0
    return sum(data) / len(data)


def _std_dev(data: List[float], period: int) -> float:
    if len(data) < period:
        return 0.0
    window = data[-period:]
    m = _mean(window)
    variance = sum((x - m) ** 2 for x in window) / period
    return math.sqrt(variance)


def _true_range(candles: List[Dict]) -> List[float]:
    """Compute True Range for each candle after the first."""
    trs: List[float] = []
    for i, c in enumerate(candles):
        h = float(c["high"])
        l = float(c["low"])
        if i == 0:
            trs.append(h - l)
        else:
            prev_close = float(candles[i - 1]["close"])
            tr = max(h - l, abs(h - prev_close), abs(l - prev_close))
            trs.append(tr)
    return trs


# ══════════════════════════════════════════════════════════════════
#  MOVING AVERAGES
# ══════════════════════════════════════════════════════════════════


def sma(candles: List[Dict], period: int = 20) -> List[float]:
    """
    Simple Moving Average.

    Returns a list the same length as *candles* where the first
    ``period - 1`` entries are 0.0 (insufficient data).
    """
    closes = _closes(candles)
    result: List[float] = []
    for i in range(len(closes)):
        if i < period - 1:
            result.append(0.0)
        else:
            window = closes[i - period + 1 : i + 1]
            result.append(sum(window) / period)
    return result


def ema(candles: List[Dict], period: int = 20) -> List[float]:
    """
    Exponential Moving Average.

    The first ``period - 1`` entries are 0.0.  Uses the standard
    multiplier  k = 2 / (period + 1)  and seeds with an SMA.
    """
    closes = _closes(candles)
    n = len(closes)
    if n < period:
        return [0.0] * n

    k = 2.0 / (period + 1)
    result: List[float] = [0.0] * (period - 1)
    # Seed EMA with SMA of the first `period` closes
    seed = sum(closes[:period]) / period
    result.append(seed)

    for i in range(period, n):
        val = closes[i] * k + result[-1] * (1 - k)
        result.append(val)

    return result


# ══════════════════════════════════════════════════════════════════
#  OSCILLATORS
# ══════════════════════════════════════════════════════════════════


def rsi(candles: List[Dict], period: int = 14) -> List[float]:
    """
    Relative Strength Index (Wilder's smoothing).

    First ``period`` entries are 50.0 (neutral) when insufficient data.
    """
    closes = _closes(candles)
    n = len(closes)
    if n < 2:
        return [50.0] * n

    deltas = [closes[i] - closes[i - 1] for i in range(1, n)]
    result: List[float] = [50.0]  # first candle — no delta yet

    # Initial average gain / loss (SMA of first `period` deltas)
    if len(deltas) < period:
        return [50.0] * n

    gains = [d if d > 0 else 0.0 for d in deltas[:period]]
    losses = [-d if d < 0 else 0.0 for d in deltas[:period]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    # Fill the first `period` candle positions with 50.0
    for _ in range(period - 1):
        result.append(50.0)

    if avg_loss == 0:
        result.append(100.0)
    else:
        rs = avg_gain / avg_loss
        result.append(100.0 - 100.0 / (1.0 + rs))

    # Wilder's smoothing for the rest
    for i in range(period, len(deltas)):
        d = deltas[i]
        gain = d if d > 0 else 0.0
        loss = -d if d < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            result.append(100.0)
        else:
            rs = avg_gain / avg_loss
            result.append(100.0 - 100.0 / (1.0 + rs))

    return result


def macd(
    candles: List[Dict],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[List[float], List[float], List[float]]:
    """
    MACD indicator.

    Returns:
        (macd_line, signal_line, histogram)
        All are lists the same length as *candles*.  Entries before
        enough data are populated with 0.0.
    """
    closes = _closes(candles)
    n = len(closes)
    if n < slow:
        zeros = [0.0] * n
        return zeros, zeros, list(zeros)

    # Compute fast and slow EMA on raw closes
    k_fast = 2.0 / (fast + 1)
    k_slow = 2.0 / (slow + 1)

    ema_fast: List[float] = [0.0] * (fast - 1)
    ema_slow: List[float] = [0.0] * (slow - 1)

    seed_fast = sum(closes[:fast]) / fast
    ema_fast.append(seed_fast)
    seed_slow = sum(closes[:slow]) / slow
    ema_slow.append(seed_slow)

    # Continue fast EMA up to slow start
    for i in range(fast, slow):
        ema_fast.append(closes[i] * k_fast + ema_fast[-1] * (1 - k_fast))

    # From slow onward, compute both
    for i in range(slow, n):
        ema_fast.append(closes[i] * k_fast + ema_fast[-1] * (1 - k_fast))
        ema_slow.append(closes[i] * k_slow + ema_slow[-1] * (1 - k_slow))

    # MACD line = fast EMA - slow EMA
    macd_line: List[float] = []
    for i in range(n):
        if i < slow - 1:
            macd_line.append(0.0)
        else:
            macd_line.append(ema_fast[i] - ema_slow[i])

    # Signal line = EMA of MACD line
    macd_nonzero_start = slow - 1
    k_signal = 2.0 / (signal + 1)
    signal_line: List[float] = [0.0] * n

    # Find first non-zero MACD
    macd_values = [v for v in macd_line]  # use all from start
    if len(macd_values) >= signal:
        idx_offset = 0
        # Use the first `signal` values from macd_line (including zeros before start)
        seed_sig = sum(macd_line[idx_offset : idx_offset + signal]) / signal
        sig_pos = idx_offset + signal - 1
        signal_line[sig_pos] = seed_sig
        for i in range(sig_pos + 1, n):
            signal_line[i] = macd_line[i] * k_signal + signal_line[i - 1] * (1 - k_signal)

    # Histogram
    histogram = [macd_line[i] - signal_line[i] for i in range(n)]

    return macd_line, signal_line, histogram


# ══════════════════════════════════════════════════════════════════
#  VOLATILITY
# ══════════════════════════════════════════════════════════════════


def bollinger_bands(
    candles: List[Dict],
    period: int = 20,
    std_dev: float = 2.0,
) -> Tuple[List[float], List[float], List[float]]:
    """
    Bollinger Bands.

    Returns:
        (upper_band, middle_band, lower_band)
        Entries before enough data are 0.0.
    """
    closes = _closes(candles)
    n = len(closes)
    upper: List[float] = [0.0] * n
    middle: List[float] = [0.0] * n
    lower: List[float] = [0.0] * n

    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        m = sum(window) / period
        variance = sum((x - m) ** 2 for x in window) / period
        sd = math.sqrt(variance)
        middle[i] = m
        upper[i] = m + std_dev * sd
        lower[i] = m - std_dev * sd

    return upper, middle, lower


def atr(candles: List[Dict], period: int = 14) -> List[float]:
    """
    Average True Range (Wilder's smoothing).

    First entry uses the first TR directly.
    Returns list same length as candles.
    """
    n = len(candles)
    if n == 0:
        return []

    trs = _true_range(candles)
    result: List[float] = [0.0] * n

    if n < period:
        # Not enough data — return raw TR where available
        return trs

    # Seed with SMA of first `period` TRs
    result[period - 1] = sum(trs[:period]) / period

    for i in range(period, n):
        result[i] = (result[i - 1] * (period - 1) + trs[i]) / period

    return result


# ══════════════════════════════════════════════════════════════════
#  TREND STRENGTH
# ══════════════════════════════════════════════════════════════════


def adx(
    candles: List[Dict],
    period: int = 14,
) -> Tuple[List[float], List[float], List[float]]:
    """
    Average Directional Index.

    Returns:
        (adx_values, plus_di, minus_di)
        All lists same length as *candles*.  Entries before enough
        data are 0.0.
    """
    n = len(candles)
    if n < 2:
        zeros = [0.0] * n
        return zeros, zeros, list(zeros)

    trs = _true_range(candles)
    plus_dms: List[float] = []
    minus_dms: List[float] = []

    for i in range(1, n):
        high_curr = float(candles[i]["high"])
        low_curr = float(candles[i]["low"])
        high_prev = float(candles[i - 1]["high"])
        low_prev = float(candles[i - 1]["low"])

        up_move = high_curr - high_prev
        down_move = low_prev - low_curr

        if up_move > down_move and up_move > 0:
            plus_dms.append(up_move)
        else:
            plus_dms.append(0.0)

        if down_move > up_move and down_move > 0:
            minus_dms.append(down_move)
        else:
            minus_dms.append(0.0)

    # We need `period` DM values to start
    if len(plus_dms) < period:
        zeros = [0.0] * n
        return zeros, zeros, list(zeros)

    # Smoothed +DM, -DM, and TR using Wilder's method
    smooth_plus_dm = sum(plus_dms[:period])
    smooth_minus_dm = sum(minus_dms[:period])
    smooth_tr = sum(trs[1 : period + 1])  # TR starts from index 0

    # DI lists (offset by 1 because DM starts from candle 1)
    plus_di_vals: List[float] = [0.0] * n
    minus_di_vals: List[float] = [0.0] * n
    dx_vals: List[float] = []

    def _calc_di(sp_dm: float, sm_dm: float, s_tr: float) -> Tuple[float, float, float]:
        if s_tr == 0:
            return 0.0, 0.0, 0.0
        pdi = 100.0 * sp_dm / s_tr
        mdi = 100.0 * sm_dm / s_tr
        di_sum = pdi + mdi
        if di_sum == 0:
            return pdi, mdi, 0.0
        dx = 100.0 * abs(pdi - mdi) / di_sum
        return pdi, mdi, dx

    pdi, mdi, dx = _calc_di(smooth_plus_dm, smooth_minus_dm, smooth_tr)
    idx = period  # DM index is period-1, candle index is period
    plus_di_vals[idx] = pdi
    minus_di_vals[idx] = mdi
    dx_vals.append(dx)

    for i in range(period, len(plus_dms)):
        smooth_plus_dm = smooth_plus_dm - smooth_plus_dm / period + plus_dms[i]
        smooth_minus_dm = smooth_minus_dm - smooth_minus_dm / period + minus_dms[i]
        smooth_tr = smooth_tr - smooth_tr / period + trs[i + 1]  # TR offset

        pdi, mdi, dx = _calc_di(smooth_plus_dm, smooth_minus_dm, smooth_tr)
        c_idx = i + 1  # candle index
        plus_di_vals[c_idx] = pdi
        minus_di_vals[c_idx] = mdi
        dx_vals.append(dx)

    # ADX = smoothed DX over `period` periods
    adx_vals: List[float] = [0.0] * n
    if len(dx_vals) >= period:
        adx_seed = sum(dx_vals[:period]) / period
        adx_start_idx = period + period  # candle index where first ADX appears
        if adx_start_idx <= n:
            adx_vals[adx_start_idx - 1] = adx_seed
            for i in range(period, len(dx_vals)):
                adx_val = (adx_vals[adx_start_idx - 2 + (i - period)] * (period - 1) + dx_vals[i]) / period
                c_idx = i + 1  # candle index
                if c_idx < n:
                    adx_vals[c_idx] = adx_val
            # For the first ADX value, place it correctly
            # Recompute to be safe
            adx_vals = [0.0] * n
            adx_vals[2 * period - 1] = adx_seed  # first ADX at candle 2*period-1
            for j in range(1, len(dx_vals) - period + 1):
                c_idx = 2 * period - 1 + j
                if c_idx < n:
                    adx_vals[c_idx] = (adx_vals[c_idx - 1] * (period - 1) + dx_vals[period + j - 1]) / period

    return adx_vals, plus_di_vals, minus_di_vals


def stochastic(
    candles: List[Dict],
    k_period: int = 14,
    d_period: int = 3,
) -> Tuple[List[float], List[float]]:
    """
    Stochastic Oscillator.

    Returns:
        (k_values, d_values)  — %K and %D lines.
        Entries before enough data are 50.0.
    """
    n = len(candles)
    k_values: List[float] = [50.0] * n

    for i in range(k_period - 1, n):
        window = candles[i - k_period + 1 : i + 1]
        highest = max(float(c["high"]) for c in window)
        lowest = min(float(c["low"]) for c in window)
        close = float(candles[i]["close"])
        if highest == lowest:
            k_values[i] = 50.0
        else:
            k_values[i] = 100.0 * (close - lowest) / (highest - lowest)

    # %D = SMA of %K over d_period
    d_values: List[float] = [50.0] * n
    for i in range(k_period - 1 + d_period - 1, n):
        window_k = k_values[i - d_period + 1 : i + 1]
        d_values[i] = sum(window_k) / d_period

    return k_values, d_values


# ══════════════════════════════════════════════════════════════════
#  PIVOT POINTS
# ══════════════════════════════════════════════════════════════════


def pivot_points(candles: List[Dict]) -> Dict[str, float]:
    """
    Classic pivot points calculated from the previous candle.

    Uses the last candle in the list as the "previous period" and
    returns a dict with: pp, r1, r2, r3, s1, s2, s3.
    """
    if not candles:
        return {"pp": 0.0, "r1": 0.0, "r2": 0.0, "r3": 0.0,
                "s1": 0.0, "s2": 0.0, "s3": 0.0}

    prev = candles[-1]
    h = float(prev["high"])
    l = float(prev["low"])
    c = float(prev["close"])

    pp = (h + l + c) / 3.0
    r1 = 2.0 * pp - l
    r2 = pp + (h - l)
    r3 = h + 2.0 * (pp - l)
    s1 = 2.0 * pp - h
    s2 = pp - (h - l)
    s3 = l - 2.0 * (h - pp)

    return {
        "pp": pp,
        "r1": r1, "r2": r2, "r3": r3,
        "s1": s1, "s2": s2, "s3": s3,
    }


# ══════════════════════════════════════════════════════════════════
#  VWAP
# ══════════════════════════════════════════════════════════════════


def vwap(candles: List[Dict]) -> List[float]:
    """
    Volume Weighted Average Price.

    Uses cumulative typical price * volume / cumulative volume.
    Returns a list the same length as *candles*.
    """
    n = len(candles)
    result: List[float] = [0.0] * n
    cum_tp_vol = 0.0
    cum_vol = 0.0

    for i, c in enumerate(candles):
        h = float(c["high"])
        l = float(c["low"])
        cl = float(c["close"])
        vol = float(c.get("volume", 0))
        tp = (h + l + cl) / 3.0
        cum_tp_vol += tp * vol
        cum_vol += vol
        if cum_vol > 0:
            result[i] = cum_tp_vol / cum_vol
        else:
            result[i] = tp  # fallback when volume is zero

    return result


# ══════════════════════════════════════════════════════════════════
#  ICHIMOKU CLOUD
# ══════════════════════════════════════════════════════════════════


def ichimoku(candles: List[Dict]) -> Dict[str, List[float]]:
    """
    Ichimoku Kinko Hyo.

    Returns a dict with keys:
        tenkan, kijun, senkou_a, senkou_b, chikou
    All are lists the same length as *candles*.
    Default periods: tenkan=9, kijun=26, senkou_b=52.
    """
    n = len(candles)
    highs = _highs(candles)
    lows = _lows(candles)
    closes = _closes(candles)

    tenkan_period = 9
    kijun_period = 26
    senkou_b_period = 52

    tenkan: List[float] = [0.0] * n
    kijun: List[float] = [0.0] * n
    senkou_a: List[float] = [0.0] * n
    senkou_b: List[float] = [0.0] * n
    chikou: List[float] = [0.0] * n

    def _midpoint(data_highs: List[float], data_lows: List[float], start: int, length: int) -> float:
        if start < 0:
            return 0.0
        end = start + length
        if end > len(data_highs):
            return 0.0
        segment_h = data_highs[start:end]
        segment_l = data_lows[start:end]
        return (max(segment_h) + min(segment_l)) / 2.0

    # Tenkan-sen (Conversion Line)
    for i in range(n):
        start = i - tenkan_period + 1
        tenkan[i] = _midpoint(highs, lows, start, tenkan_period)

    # Kijun-sen (Base Line)
    for i in range(n):
        start = i - kijun_period + 1
        kijun[i] = _midpoint(highs, lows, start, kijun_period)

    # Senkou Span A (shifted forward 26 periods)
    for i in range(n):
        avg = (tenkan[i] + kijun[i]) / 2.0
        # Shift forward by 26
        forward_idx = i + kijun_period
        if forward_idx < n:
            senkou_a[forward_idx] = avg

    # Senkou Span B (shifted forward 26 periods)
    for i in range(n):
        start = i - senkou_b_period + 1
        mid = _midpoint(highs, lows, start, senkou_b_period)
        forward_idx = i + kijun_period
        if forward_idx < n:
            senkou_b[forward_idx] = mid

    # Chikou Span (lagging — shifted back 26 periods)
    for i in range(n):
        lag_idx = i - kijun_period
        if lag_idx >= 0:
            chikou[lag_idx] = closes[i]

    return {
        "tenkan": tenkan,
        "kijun": kijun,
        "senkou_a": senkou_a,
        "senkou_b": senkou_b,
        "chikou": chikou,
    }


# ══════════════════════════════════════════════════════════════════
#  FIBONACCI RETRACEMENT
# ══════════════════════════════════════════════════════════════════


def fibonacci_levels(high: float, low: float) -> Dict[str, float]:
    """
    Fibonacci retracement levels between a high and low price.

    Returns a dict with keys: 0.236, 0.382, 0.5, 0.618, 0.786, 1.0
    Values are retracement prices from high to low.
    """
    diff = high - low
    return {
        "0.236": high - diff * 0.236,
        "0.382": high - diff * 0.382,
        "0.5": high - diff * 0.5,
        "0.618": high - diff * 0.618,
        "0.786": high - diff * 0.786,
        "1.0": low,
    }
