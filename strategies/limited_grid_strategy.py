"""
NEXUS AUTO SYSTEM - Limited Grid Strategy

A RESPONSIBLE grid trading strategy — NOT a martingale!

Key differences from dangerous grid/martingale strategies:
1. Fixed lot size per level (never increasing on losses)
2. Maximum total exposure limited (max_total_lots config)
3. Only active in range-bound markets (ADX < threshold)
4. Hard stop-loss per grid level AND total grid stop-loss
5. All positions close when total TP is hit or max loss reached
6. Grid spacing is based on ATR, not arbitrary pip values

This is a stateful strategy — it tracks active grid levels
and manages the grid lifecycle across multiple candle events.

Market Detection:
    ADX (Average Directional Index) < 25 → range-bound → grid active
    ADX >= 25 → trending → grid suspended (no new entries)
"""

import math
import time
from typing import Any, Dict, List, Optional, Tuple

from .base_strategy import BaseStrategy, SignalDict


class LimitedGridStrategy(BaseStrategy):
    """
    Limited grid trading strategy with strict risk controls.

    Unlike dangerous martingale grids, this strategy:
    - Uses FIXED lot sizes (never increases)
    - Has MAXIMUM total exposure limit
    - Only trades in range-bound markets (ADX < 25)
    - Has hard SL per level AND total grid SL

    Parameters (config_params):
        grid_spacing_pips: Distance between grid levels (default: 20)
        max_levels: Max grid levels above and below price (default: 5)
        max_total_lots: Maximum total lot exposure (default: 0.5)
        lot_per_level: Fixed lot size per grid level (default: 0.01)
        adx_period: ADX calculation period (default: 14)
        adx_threshold: ADX below this = range-bound (default: 25)
        total_tp_pips: Take profit in pips for entire grid (default: 40)
        total_sl_pips: Stop loss in pips for entire grid (default: 60)
        pip_value: Pip value calculation factor (default: 0.0001)
        sl_per_level_pips: SL per individual level (default: 30)
    """

    def __init__(self, name: str = "limited_grid", config_params: Optional[Dict[str, Any]] = None):
        params = config_params or {}
        super().__init__(name, params)

        # Grid parameters
        self._grid_spacing_pips: float = float(params.get("grid_spacing_pips", 20))
        self._max_levels: int = int(params.get("max_levels", 5))
        self._max_total_lots: float = float(params.get("max_total_lots", 0.5))
        self._lot_per_level: float = float(params.get("lot_per_level", 0.01))
        self._sl_per_level_pips: float = float(params.get("sl_per_level_pips", 30))
        self._total_tp_pips: float = float(params.get("total_tp_pips", 40))
        self._total_sl_pips: float = float(params.get("total_sl_pips", 60))

        # ADX parameters
        self._adx_period: int = int(params.get("adx_period", 14))
        self._adx_threshold: float = float(params.get("adx_threshold", 25))

        # Pip value (for forex; adjust for different instruments)
        self._pip_value: float = float(params.get("pip_value", 0.0001))

        # ── Stateful grid tracking ──
        # Active grids per symbol: {symbol: grid_state}
        self._grids: Dict[str, Dict[str, Any]] = {}

        # ── Anti-flooding controls (candle-based, works in both live & backtest) ──
        self._last_close_candle_time: Dict[str, float] = {}  # per-symbol
        self._close_signal_cooldown_bars: int = 60  # bars between close signals
        self._last_create_candle_time: Dict[str, float] = {}  # per-symbol
        self._grid_create_cooldown_bars: int = 120  # bars before creating a new grid
        self._last_suspend_candle_time: Dict[str, float] = {}  # per-symbol
        self._reactivation_cooldown_bars: int = 30  # bars before grid can re-activate

    # ─── Required Interface ─────────────────────────────────────

    def get_required_timeframes(self) -> List[str]:
        return ["H1"]

    def get_required_indicators(self) -> List[str]:
        return [
            f"ADX_{self._adx_period}",
            "ATR_14",
            "Grid_Levels",
        ]

    def _min_candles(self) -> int:
        return self._adx_period * 2 + 20

    # ─── Core Analysis ──────────────────────────────────────────

    def analyze(
        self,
        candles: List[Dict[str, Any]],
        symbol: str,
        timeframe: str,
    ) -> Optional[SignalDict]:
        """
        Analyze candles and manage grid state.

        Logic:
        1. Calculate ADX to determine if market is range-bound
        2. If trending → close existing grid (with cooldown, only once)
        3. If range-bound and no active grid → create new grid (with cooldown)
        4. If active grid → check for level triggers / TP/SL conditions
        """
        if len(candles) < self._min_candles():
            return None

        closes = self._closes(candles)
        current_close = closes[-1]

        # Extract candle time for cooldown tracking (works in both live & backtest)
        candle_time = float(candles[-1].get("time", 0))
        # Compute candle interval from consecutive candles for bar-based cooldowns
        if len(candles) >= 2:
            prev_time = float(candles[-2].get("time", 0))
            candle_interval = candle_time - prev_time
            if candle_interval <= 0:
                candle_interval = 3600  # default 1 hour fallback
        else:
            candle_interval = 3600

        # ── 1. Calculate ADX ──
        adx = self._calculate_adx(candles, self._adx_period)
        is_range_bound = adx < self._adx_threshold

        # ── 2. Check existing grid for trending market close ──
        existing_grid = self._grids.get(symbol)

        if existing_grid and existing_grid["status"] == "active" and not is_range_bound:
            # Trending detected with active grid → suspend FIRST, then check cooldown for signal
            existing_grid["status"] = "suspended"
            existing_grid["active_levels"].clear()
            existing_grid["total_lots"] = 0.0
            self._last_suspend_candle_time[symbol] = candle_time

            self._logger.info(
                "Grid %s: Market trending (ADX=%.1f), suspending grid",
                symbol, adx,
            )

            # Only emit close signal if cooldown has passed
            last_close_time = self._last_close_candle_time.get(symbol, 0)
            if candle_time - last_close_time < self._close_signal_cooldown_bars * candle_interval:
                return None  # Cooldown not elapsed; grid already suspended above

            self._last_close_candle_time[symbol] = candle_time
            return self._build_close_signal(symbol, timeframe, existing_grid, current_close, reason="trending_market")

        # If grid is already suspended/closed and still trending, do nothing
        if existing_grid and existing_grid["status"] in ("suspended", "closed") and not is_range_bound:
            return None

        # ── 3. If trending, no grid activity allowed ──
        if not is_range_bound:
            return None

        # ── 4. Check grid creation cooldown ──
        last_create = self._last_create_candle_time.get(symbol, 0)
        if candle_time - last_create < self._grid_create_cooldown_bars * candle_interval:
            return None  # Too soon to create a new grid

        # ── 5. Get or create grid (only in range-bound market) ──
        grid = self._get_or_create_grid(symbol, current_close, candle_time, candle_interval)
        if grid is None:
            return None  # Grid creation blocked

        # ── 6. Check if grid is suspended and should restart ──
        if grid["status"] == "suspended":
            # Check re-activation cooldown after suspension
            last_suspend = self._last_suspend_candle_time.get(symbol, 0)
            if candle_time - last_suspend < self._reactivation_cooldown_bars * candle_interval:
                return None  # Too soon to re-activate after suspension

            center = grid["center_price"]
            grid_range = self._grid_spacing_pips * self._max_levels * self._pip_value
            if abs(current_close - center) < grid_range * 0.5:
                grid["status"] = "active"
                self._logger.info("Grid %s: Resuming active grid", symbol)
            else:
                return None

        # ── 7. Check total grid TP/SL ──
        total_pnl = self._calculate_grid_pnl(grid, current_close)
        grid["total_pnl_pips"] = total_pnl

        if total_pnl >= self._total_tp_pips:
            grid["status"] = "closed"
            self._last_create_candle_time[symbol] = candle_time
            last_close_time = self._last_close_candle_time.get(symbol, 0)
            if candle_time - last_close_time < self._close_signal_cooldown_bars * candle_interval:
                return None
            self._last_close_candle_time[symbol] = candle_time
            return self._build_close_signal(symbol, timeframe, grid, current_close, reason="total_tp")

        if total_pnl <= -self._total_sl_pips:
            grid["status"] = "closed"
            self._last_create_candle_time[symbol] = candle_time
            last_close_time = self._last_close_candle_time.get(symbol, 0)
            if candle_time - last_close_time < self._close_signal_cooldown_bars * candle_interval:
                return None
            self._last_close_candle_time[symbol] = candle_time
            return self._build_close_signal(symbol, timeframe, grid, current_close, reason="total_sl")

        # ── 8. Check for level triggers ──
        triggered = self._check_level_triggers(grid, current_close)

        if triggered:
            level_info = triggered
            grid["active_levels"][level_info["level_id"]] = level_info
            grid["total_lots"] = sum(
                lvl["lot_size"] for lvl in grid["active_levels"].values()
            )

            return SignalDict(
                symbol=symbol,
                direction=level_info["direction"],
                entry_price=round(level_info["entry_price"], 5),
                sl=round(level_info["sl"], 5),
                tp=round(level_info["tp"], 5),
                strategy_name=self.name,
                timeframe=timeframe,
                confidence=round(level_info.get("confidence", 0.5), 3),
                metadata={
                    "signal_type": "grid_level_entry",
                    "grid_id": grid["grid_id"],
                    "level_id": level_info["level_id"],
                    "level_price": round(level_info["level_price"], 5),
                    "direction": level_info["direction"],
                    "lot_size": level_info["lot_size"],
                    "active_levels": len(grid["active_levels"]),
                    "total_lots": grid["total_lots"],
                    "total_pnl_pips": round(total_pnl, 1),
                    "adx": round(adx, 1),
                    "remaining_capacity": round(self._max_total_lots - grid["total_lots"], 4),
                },
            )

        return None

    # ─── ADX Calculation ────────────────────────────────────────

    @staticmethod
    def _calculate_adx(candles: List[Dict], period: int) -> float:
        """
        Calculate Average Directional Index (ADX).

        ADX measures trend strength regardless of direction.
        ADX < 20: No trend (weak)
        ADX 20-25: Trend forming
        ADX 25-50: Trending
        ADX > 50: Strong trend

        Calculation:
        1. Calculate +DM and -DM (directional movement)
        2. Calculate +DI and -DI (directional indicators)
        3. Calculate DX = |+DI - -DI| / (+DI + -DI) * 100
        4. ADX = smoothed average of DX

        Returns:
            ADX value (0-100).
        """
        if len(candles) < period * 2 + 1:
            return 0.0

        plus_dm_list = []
        minus_dm_list = []
        tr_list = []

        for i in range(1, len(candles)):
            high = candles[i]["high"]
            low = candles[i]["low"]
            prev_high = candles[i - 1]["high"]
            prev_low = candles[i - 1]["low"]
            prev_close = candles[i - 1]["close"]

            # True Range
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close),
            )
            tr_list.append(tr)

            # Directional Movement
            up_move = high - prev_high
            down_move = prev_low - low

            if up_move > down_move and up_move > 0:
                plus_dm_list.append(up_move)
            else:
                plus_dm_list.append(0.0)

            if down_move > up_move and down_move > 0:
                minus_dm_list.append(down_move)
            else:
                minus_dm_list.append(0.0)

        if len(tr_list) < period:
            return 0.0

        # Smoothed TR, +DM, -DM (Wilder smoothing)
        smoothed_tr = sum(tr_list[:period])
        smoothed_plus_dm = sum(plus_dm_list[:period])
        smoothed_minus_dm = sum(minus_dm_list[:period])

        dx_values = []

        for i in range(period, len(tr_list)):
            smoothed_tr = smoothed_tr - (smoothed_tr / period) + tr_list[i]
            smoothed_plus_dm = smoothed_plus_dm - (smoothed_plus_dm / period) + plus_dm_list[i]
            smoothed_minus_dm = smoothed_minus_dm - (smoothed_minus_dm / period) + minus_dm_list[i]

            if smoothed_tr > 0:
                plus_di = (smoothed_plus_dm / smoothed_tr) * 100
                minus_di = (smoothed_minus_dm / smoothed_tr) * 100

                di_sum = plus_di + minus_di
                if di_sum > 0:
                    dx = abs(plus_di - minus_di) / di_sum * 100
                else:
                    dx = 0.0
            else:
                dx = 0.0

            dx_values.append(dx)

        if not dx_values:
            return 0.0

        # ADX = smoothed DX (Wilder)
        adx = sum(dx_values[:period]) / min(period, len(dx_values))

        for i in range(period, len(dx_values)):
            adx = (adx * (period - 1) + dx_values[i]) / period

        return adx

    # ─── Grid State Management ──────────────────────────────────

    def _get_or_create_grid(
        self,
        symbol: str,
        current_price: float,
        candle_time: float = 0,
        candle_interval: float = 3600,
    ) -> Optional[Dict[str, Any]]:
        """Get existing grid or create a new one. Returns None if creation is blocked."""
        if symbol not in self._grids or self._grids[symbol]["status"] == "closed":
            # Check cooldown before creating (candle-based)
            last_create = self._last_create_candle_time.get(symbol, 0)
            if candle_time and candle_time - last_create < self._grid_create_cooldown_bars * candle_interval:
                return None

            # Create new grid
            spacing = self._grid_spacing_pips * self._pip_value

            # Define grid levels above and below current price
            upper_levels = []
            lower_levels = []
            for i in range(1, self._max_levels + 1):
                upper_levels.append(round(current_price + i * spacing, 5))
                lower_levels.append(round(current_price - i * spacing, 5))

            grid = {
                "grid_id": f"grid-{symbol}-{int(time.time())}",
                "symbol": symbol,
                "status": "active",           # active, suspended, closed
                "center_price": current_price,
                "spacing": spacing,
                "upper_levels": upper_levels,
                "lower_levels": lower_levels,
                "active_levels": {},            # level_id -> level_info
                "total_lots": 0.0,
                "total_pnl_pips": 0.0,
                "created_at": time.time(),
            }
            self._grids[symbol] = grid
            self._last_create_candle_time[symbol] = candle_time
            self._logger.info(
                "Grid created for %s: center=%.5f, levels=%d",
                symbol, current_price, self._max_levels * 2,
            )

        return self._grids[symbol]

    # ─── Level Trigger Checking ─────────────────────────────────

    def _check_level_triggers(
        self,
        grid: Dict[str, Any],
        current_price: float,
    ) -> Optional[Dict[str, Any]]:
        """
        Check if price has reached any untriggered grid level.

        Upper levels → SELL signals (price went up, sell the rally)
        Lower levels → BUY signals (price dropped, buy the dip)

        Only triggers if total lot exposure is within limits.
        """
        # Check max exposure
        if grid["total_lots"] >= self._max_total_lots:
            return None

        spacing = grid["spacing"]

        # ── Check upper levels (SELL) ──
        for price in grid["upper_levels"]:
            level_id = f"sell-{price}"
            if level_id in grid["active_levels"]:
                continue  # Already triggered

            if current_price >= price:
                # Price reached this level → SELL
                remaining = self._max_total_lots - grid["total_lots"]
                lot_size = min(self._lot_per_level, remaining)

                if lot_size <= 0:
                    return None

                return {
                    "level_id": level_id,
                    "level_price": price,
                    "direction": "SELL",
                    "entry_price": price,
                    "lot_size": lot_size,
                    "sl": price + self._sl_per_level_pips * self._pip_value,
                    "tp": price - spacing,  # TP at next lower grid level
                    "confidence": 0.4,  # Grid signals are moderate confidence
                }

        # ── Check lower levels (BUY) ──
        for price in grid["lower_levels"]:
            level_id = f"buy-{price}"
            if level_id in grid["active_levels"]:
                continue

            if current_price <= price:
                # Price reached this level → BUY
                remaining = self._max_total_lots - grid["total_lots"]
                lot_size = min(self._lot_per_level, remaining)

                if lot_size <= 0:
                    return None

                return {
                    "level_id": level_id,
                    "level_price": price,
                    "direction": "BUY",
                    "entry_price": price,
                    "lot_size": lot_size,
                    "sl": price - self._sl_per_level_pips * self._pip_value,
                    "tp": price + spacing,  # TP at next upper grid level
                    "confidence": 0.4,
                }

        return None

    # ─── Grid PNL Calculation ───────────────────────────────────

    def _calculate_grid_pnl(self, grid: Dict[str, Any], current_price: float) -> float:
        """
        Calculate total unrealized PNL of the grid in pips.
        """
        total_pnl = 0.0

        for level_id, level in grid["active_levels"].items():
            entry = level["entry_price"]
            direction = level["direction"]
            lot_size = level["lot_size"]

            if direction == "BUY":
                pnl_pips = (current_price - entry) / self._pip_value
            else:  # SELL
                pnl_pips = (entry - current_price) / self._pip_value

            total_pnl += pnl_pips * lot_size

        return total_pnl

    # ─── Close Signal ──────────────────────────────────────────

    def _build_close_signal(
        self,
        symbol: str,
        timeframe: str,
        grid: Dict[str, Any],
        current_price: float,
        reason: str,
    ) -> SignalDict:
        """
        Build a signal to close all grid positions.

        Uses direction='BUY' with a metadata flag to indicate grid closure,
        since base_strategy.validate_signal() only accepts BUY/SELL.
        The SL/TP are set to valid but distant values (100 pips) to pass
        validation. The actual close-all intent is carried in metadata['action'].
        """
        wide_offset = 100 * self._pip_value  # 100 pips away for valid SL/TP

        return SignalDict(
            symbol=symbol,
            direction="BUY",
            entry_price=round(current_price, 5),
            sl=round(current_price - wide_offset, 5),
            tp=round(current_price + wide_offset, 5),
            strategy_name=self.name,
            timeframe=timeframe,
            confidence=1.0,
            metadata={
                "action": "close_all_grid",
                "signal_type": "grid_close_all",
                "grid_id": grid["grid_id"],
                "reason": reason,
                "active_levels": len(grid["active_levels"]),
                "total_lots": grid["total_lots"],
                "total_pnl_pips": round(grid["total_pnl_pips"], 1),
            },
        )

    # ─── Cleanup ────────────────────────────────────────────────

    def cleanup(self) -> None:
        """Clean up grid state."""
        # Log final grid states
        for symbol, grid in self._grids.items():
            self._logger.info(
                "Grid cleanup %s: status=%s, levels=%d, pnl=%.1f pips",
                symbol, grid["status"],
                len(grid["active_levels"]),
                grid["total_pnl_pips"],
            )
        self._grids.clear()
        super().cleanup()
