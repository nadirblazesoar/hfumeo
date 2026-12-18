# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Risk Engine

The central risk authority and GATEKEEPER for all trade execution.
No trade executes without passing through this engine.

Chains all risk checks in order:
    1. is_risk_paused()        — emergency pause
    2. check_position_limit()   — max open positions
    3. check_risk_per_trade()   — max risk % per trade
    4. check_daily_loss_limit() — daily loss limit
    5. check_drawdown_limit()   — max drawdown
    6. check_correlation()      — correlation with existing positions
    7. check_risk_reward()      — minimum R:R ratio

Subscriptions:
    SIGNAL_GENERATED    -> automatically run check_signal
    RISK_CHECK_REQUEST  -> explicit risk check request

Published Events:
    RISK_APPROVED       -> signal passed all checks
    RISK_REJECTED       -> signal failed a check (includes reason)

This is a service class used BY agents — NOT a BaseAgent subclass.
"""

import logging
import threading
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from core.config import get_config
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager
from database.models import SignalStatus
from database.repositories import DatabaseManager
from trading.risk.drawdown_guard import DrawdownGuard, get_drawdown_guard
from trading.risk.daily_loss_guard import DailyLossGuard, get_daily_loss_guard
from trading.risk.correlation_checker import CorrelationChecker, get_correlation_checker

logger = logging.getLogger(__name__)


# ─── Pip value reference table (approximate) ──────────────────────
# Used when MT5 symbol info is unavailable.
# Maps common symbols to their approximate pip value in USD for 1 standard lot.
_PIP_VALUE_USD: Dict[str, float] = {
    "EURUSD": 10.0,
    "GBPUSD": 10.0,
    "AUDUSD": 10.0,
    "NZDUSD": 10.0,
    "USDCAD": 8.0,
    "USDCHF": 10.0,
    "USDJPY": 6.5,
    "XAUUSD": 100.0,
}


class RiskEngine:
    """
    Central risk authority — the GATEKEEPER for all trade execution.

    Every signal must pass through check_signal() before execution.
    The engine chains multiple risk checks and only approves signals
    that pass ALL checks.

    Provides position sizing based on risk percentage and SL distance.
    Supports emergency pause/resume controls.

    Usage::

        engine = RiskEngine()
        engine.initialize()

        approved, reason = engine.check_signal(signal_data)
        if approved:
            lot_size = engine.calculate_position_size(signal_data)
    """

    _instance: Optional["RiskEngine"] = None

    def __new__(cls) -> "RiskEngine":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._config = get_config()
        self._bus: EventBus = get_event_bus()
        self._state: SystemStateManager = get_state_manager()
        self._db: DatabaseManager = DatabaseManager()

        # Sub-guard instances
        self._drawdown_guard: DrawdownGuard = get_drawdown_guard()
        self._daily_loss_guard: DailyLossGuard = get_daily_loss_guard()
        self._correlation_checker: CorrelationChecker = get_correlation_checker()

        # Config values
        self._max_risk_per_trade_pct: float = self._config.risk.max_risk_per_trade_pct
        self._max_open_positions: int = self._config.risk.max_open_positions
        self._min_risk_reward: float = self._config.risk.min_risk_reward

        # Emergency pause
        self._manually_paused: bool = False
        self._pause_reason: str = ""

        # Thread safety
        self._lock = threading.RLock()

        # Statistics
        self._stats = {
            "signals_checked": 0,
            "signals_approved": 0,
            "signals_rejected": 0,
            "rejection_reasons": {},
        }

        logger.info(
            "RiskEngine initialized (max_risk=%.1f%%, max_positions=%d, min_rr=%.1f)",
            self._max_risk_per_trade_pct,
            self._max_open_positions,
            self._min_risk_reward,
        )

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to events and initialize sub-guards."""
        self._bus.subscribe(EventType.SIGNAL_GENERATED, self.handle_event)
        self._bus.subscribe(EventType.RISK_CHECK_REQUEST, self.handle_event)

        # Initialize sub-guards
        self._drawdown_guard.initialize()
        self._daily_loss_guard.initialize()
        self._correlation_checker.initialize()

        logger.info("RiskEngine subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events and shut down sub-guards."""
        self._bus.unsubscribe(EventType.SIGNAL_GENERATED, self.handle_event)
        self._bus.unsubscribe(EventType.RISK_CHECK_REQUEST, self.handle_event)

        self._drawdown_guard.shutdown()
        self._daily_loss_guard.shutdown()
        self._correlation_checker.shutdown()

        logger.info("RiskEngine shut down")

    # ══════════════════════════════════════════════════════════════
    #  MAIN RISK CHECK — The GATEKEEPER method
    # ══════════════════════════════════════════════════════════════

    def check_signal(self, signal: Dict[str, Any]) -> Tuple[bool, str]:
        """
        The MAIN method that chains all risk checks.

        Every signal must pass through this method before execution.
        Checks are evaluated in priority order; if ANY check fails,
        the signal is rejected immediately.

        If ALL pass -> publishes RISK_APPROVED, updates signal status, returns True.
        If ANY fails -> publishes RISK_REJECTED, logs reason, returns False.

        Args:
            signal: Signal data dict with keys:
                - signal_id: int (DB row ID)
                - uid: str (signal tracking UID)
                - symbol: str
                - direction: str ("BUY" or "SELL")
                - entry: float
                - sl: float
                - tp: float
                - strategy: str
                - timeframe: str
                - confidence: float

        Returns:
            Tuple of (approved: bool, reason: str).
            reason is empty string on approval, rejection reason otherwise.
        """
        symbol = signal.get("symbol", "UNKNOWN")
        direction = signal.get("direction", "")
        strategy = signal.get("strategy", "")
        signal_id = signal.get("signal_id")
        signal_uid = signal.get("uid", "")

        with self._lock:
            self._stats["signals_checked"] += 1

        logger.info(
            "─── RISK CHECK: %s %s [%s] ───",
            direction, symbol, strategy,
        )

        # ── Check 1: Emergency pause ──────────────────────────────
        approved, reason = self._check_risk_paused()
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 2: Position limit ───────────────────────────────
        approved, reason = self._check_position_limit()
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 3: Risk per trade ───────────────────────────────
        approved, reason = self._check_risk_per_trade(signal)
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 4: Daily loss limit ─────────────────────────────
        approved, reason = self._check_daily_loss_limit()
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 5: Drawdown limit ───────────────────────────────
        approved, reason = self._check_drawdown_limit()
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 6: Correlation ──────────────────────────────────
        approved, reason = self._check_correlation(signal)
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── Check 7: Risk:Reward ratio ────────────────────────────
        approved, reason = self._check_risk_reward(signal)
        if not approved:
            return self._reject(signal, reason, signal_id)

        # ── ALL CHECKS PASSED ─────────────────────────────────────
        return self._approve(signal)

    # ══════════════════════════════════════════════════════════════
    #  POSITION SIZING
    # ══════════════════════════════════════════════════════════════

    def calculate_position_size(self, signal: Dict[str, Any]) -> float:
        """
        Calculate the appropriate lot size based on risk parameters.

        Formula:
            risk_amount = equity * (max_risk_per_trade_pct / 100)
            sl_distance = |entry - sl|  (in price terms)
            pip_value = pip value per lot for the symbol
            sl_pips = sl_distance / pip_size
            lot_size = risk_amount / (sl_pips * pip_value_per_lot)

        Falls back to a simple equity-based calculation if pip values
        cannot be determined.

        Args:
            signal: Signal data dict with entry, sl, symbol keys.

        Returns:
            Calculated lot size (rounded to 2 decimal places).
            Returns 0.0 if calculation fails.
        """
        entry = signal.get("entry") or signal.get("entry_price")
        sl = signal.get("sl")
        symbol = signal.get("symbol", "")

        if not entry or not sl or entry <= 0 or sl <= 0:
            logger.error(
                "Cannot calculate position size: invalid entry=%.2f sl=%.2f",
                entry or 0, sl or 0,
            )
            return 0.0

        # Get account equity
        equity = self._get_account_equity()
        if equity <= 0:
            logger.warning(
                "Cannot calculate position size: equity=%.2f", equity,
            )
            return 0.0

        # Risk amount in account currency
        risk_amount = equity * (self._max_risk_per_trade_pct / 100.0)

        # SL distance in price terms
        sl_distance = abs(entry - sl)
        if sl_distance == 0:
            logger.error("Cannot calculate position size: SL distance is zero")
            return 0.0

        # Try to get pip value from MT5 for accurate calculation
        pip_value_per_lot = self._get_pip_value(symbol)

        if pip_value_per_lot and pip_value_per_lot > 0:
            # Determine pip size based on the symbol
            pip_size = self._get_pip_size(symbol)
            sl_pips = sl_distance / pip_size if pip_size > 0 else sl_distance

            # lot_size = risk_amount / (sl_pips * pip_value_per_lot)
            lot_size = risk_amount / (sl_pips * pip_value_per_lot)
        else:
            # Fallback: simple estimate using approximate pip values
            approx_pip_value = _PIP_VALUE_USD.get(symbol, 10.0)
            pip_size = self._get_pip_size(symbol)
            sl_pips = sl_distance / pip_size if pip_size > 0 else sl_distance
            lot_size = risk_amount / (sl_pips * approx_pip_value)
            logger.debug(
                "Using approximate pip value for %s: %.2f USD/lot/pip",
                symbol, approx_pip_value,
            )

        # Ensure non-negative and apply reasonable bounds
        lot_size = max(0.0, lot_size)

        # Round to 2 decimal places (standard lot step)
        lot_size = round(lot_size, 2)

        # Apply minimum lot size of 0.01
        lot_size = max(lot_size, 0.01)

        logger.info(
            "Position size: %.2f lots for %s (equity=%.2f risk=%.2f%% "
            "sl_dist=%.5f risk_amount=%.2f)",
            lot_size, symbol, equity, self._max_risk_per_trade_pct,
            sl_distance, risk_amount,
        )

        return lot_size

    # ══════════════════════════════════════════════════════════════
    #  EMERGENCY CONTROLS
    # ══════════════════════════════════════════════════════════════

    def pause_risk(self, reason: str) -> None:
        """
        Emergency pause: reject all new signals until resumed.

        This is a manual override that blocks ALL new trades regardless
        of other risk check results.

        Args:
            reason: Human-readable reason for the pause.
        """
        with self._lock:
            self._manually_paused = True
            self._pause_reason = reason

        self._state.set_risk_paused(True, reason=f"Manual pause: {reason}")

        self._bus.publish_simple(
            EventType.RISK_LIMIT_BREACHED,
            data={
                "type": "manual_pause",
                "reason": reason,
            },
            source="risk_engine",
        )

        logger.warning("⚠ RISK ENGINE PAUSED: %s", reason)

    def resume_risk(self) -> None:
        """
        Resume risk checking after a manual pause.

        Note: This does NOT reset drawdown or daily loss guards.
        Those guards have their own reset mechanisms.
        """
        with self._lock:
            self._manually_paused = False
            self._pause_reason = ""

        # Only clear the state manager's risk_paused if no guard is breached
        if not self._drawdown_guard.is_breached() and not self._daily_loss_guard.is_breached():
            self._state.set_risk_paused(False)

        logger.info("Risk engine resumed — checks active")

    def is_risk_paused(self) -> bool:
        """
        Check if the risk engine is currently paused.

        Returns:
            True if manually paused or system-level pause is active.
        """
        with self._lock:
            if self._manually_paused:
                return True
        return self._state.risk_paused

    # ══════════════════════════════════════════════════════════════
    #  RISK SUMMARY
    # ══════════════════════════════════════════════════════════════

    def get_risk_summary(self) -> Dict[str, Any]:
        """
        Return a comprehensive summary of current risk metrics.

        Includes:
        - Risk engine state (paused, stats)
        - Drawdown guard status
        - Daily loss guard status
        - Correlation checker status
        - Configured limits

        Returns:
            Dict with all risk metrics.
        """
        with self._lock:
            stats = dict(self._stats)

        return {
            "risk_paused": self.is_risk_paused(),
            "manual_pause": self._manually_paused,
            "pause_reason": self._pause_reason,
            "stats": stats,
            "limits": {
                "max_risk_per_trade_pct": self._max_risk_per_trade_pct,
                "max_open_positions": self._max_open_positions,
                "min_risk_reward": self._min_risk_reward,
            },
            "drawdown": self._drawdown_guard.get_status(),
            "daily_loss": self._daily_loss_guard.get_status(),
            "correlation": self._correlation_checker.get_status(),
            "open_positions": self._state.open_position_count,
        }

    # ══════════════════════════════════════════════════════════════
    #  EVENT HANDLER
    # ══════════════════════════════════════════════════════════════

    def handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        SIGNAL_GENERATED:   Extract signal data and run check_signal automatically.
        RISK_CHECK_REQUEST: Explicit risk check request (same as SIGNAL_GENERATED).
        """
        try:
            if event.type in (EventType.SIGNAL_GENERATED, EventType.RISK_CHECK_REQUEST):
                signal_data = event.data
                if not signal_data:
                    logger.warning(
                        "Received %s with empty data", event.type.value,
                    )
                    return

                logger.info(
                    "Risk check triggered by %s: %s %s",
                    event.type.value,
                    signal_data.get("direction", ""),
                    signal_data.get("symbol", ""),
                )

                self.check_signal(signal_data)

        except Exception as e:
            logger.error("RiskEngine event handler error: %s", e)
            self._state.record_error("risk_engine", str(e))

    # ══════════════════════════════════════════════════════════════
    #  INDIVIDUAL RISK CHECKS (private)
    # ══════════════════════════════════════════════════════════════

    def _check_risk_paused(self) -> Tuple[bool, str]:
        """
        Check 1: Is the risk system paused?

        Rejects if:
        - Manual pause is active
        - System-level risk pause (from guards)

        Returns:
            (True, "") if not paused, (False, reason) if paused.
        """
        if self._manually_paused:
            return False, f"Risk engine manually paused: {self._pause_reason}"

        if self._state.risk_paused:
            return False, "System risk is paused (guard breach or external trigger)"

        return True, ""

    def _check_position_limit(self) -> Tuple[bool, str]:
        """
        Check 2: Are we at the maximum open positions?

        Returns:
            (True, "") if under limit, (False, reason) if at/over limit.
        """
        open_count = self._state.open_position_count

        if open_count >= self._max_open_positions:
            return False, (
                f"Position limit reached: {open_count}/{self._max_open_positions}"
            )

        return True, ""

    def _check_risk_per_trade(self, signal: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Check 3: Is the risk per trade within acceptable limits?

        Calculates the potential loss if stopped out and ensures it
        does not exceed the configured max_risk_per_trade_pct of equity.

        Returns:
            (True, "") if within limit, (False, reason) if exceeded.
        """
        entry = signal.get("entry") or signal.get("entry_price")
        sl = signal.get("sl")
        lot_size = signal.get("lot_size", 0.0)

        if not entry or not sl or entry <= 0 or sl <= 0:
            # If no SL provided, cannot evaluate risk per trade.
            # This is caught by the R:R check later, but log here too.
            logger.warning("Risk per trade check: missing entry or SL")
            return True, ""  # Let it pass to other checks

        equity = self._get_account_equity()
        if equity <= 0:
            logger.warning("Risk per trade check: invalid equity %.2f", equity)
            return True, ""  # Cannot evaluate, let other checks handle it

        # Calculate potential loss
        sl_distance = abs(entry - sl)
        pip_value_per_lot = self._get_pip_value(signal.get("symbol", ""))
        pip_size = self._get_pip_size(signal.get("symbol", ""))

        # If we have lot_size from signal, calculate actual risk
        if lot_size and lot_size > 0:
            if pip_value_per_lot and pip_value_per_lot > 0 and pip_size > 0:
                sl_pips = sl_distance / pip_size
                potential_loss = sl_pips * pip_value_per_lot * lot_size
            else:
                # Fallback: approximate
                approx_pip = _PIP_VALUE_USD.get(signal.get("symbol", ""), 10.0)
                sl_pips = sl_distance / pip_size if pip_size > 0 else sl_distance
                potential_loss = sl_pips * approx_pip * lot_size
        else:
            # No lot_size in signal — check against max risk at 1 lot
            if pip_value_per_lot and pip_value_per_lot > 0 and pip_size > 0:
                sl_pips = sl_distance / pip_size
                potential_loss = sl_pips * pip_value_per_lot
            else:
                potential_loss = sl_distance * 10000  # rough estimate

        risk_pct = (potential_loss / equity) * 100.0

        if risk_pct > self._max_risk_per_trade_pct:
            return False, (
                f"Risk per trade {risk_pct:.2f}% exceeds limit "
                f"{self._max_risk_per_trade_pct}% "
                f"(potential loss={potential_loss:.2f} equity={equity:.2f})"
            )

        return True, ""

    def _check_daily_loss_limit(self) -> Tuple[bool, str]:
        """
        Check 4: Has the daily loss limit been breached?

        Returns:
            (True, "") if under limit, (False, reason) if breached.
        """
        if self._daily_loss_guard.is_breached():
            return False, (
                f"Daily loss limit breached: "
                f"{self._daily_loss_guard.get_daily_loss_pct():.2f}% / "
                f"{self._daily_loss_guard.max_daily_loss_pct:.1f}%"
            )

        return True, ""

    def _check_drawdown_limit(self) -> Tuple[bool, str]:
        """
        Check 5: Has the maximum drawdown been breached?

        Returns:
            (True, "") if under limit, (False, reason) if breached.
        """
        if self._drawdown_guard.is_breached():
            return False, (
                f"Max drawdown breached: "
                f"{self._drawdown_guard.get_drawdown_pct():.2f}% / "
                f"{self._drawdown_guard.max_drawdown_pct:.1f}%"
            )

        return True, ""

    def _check_correlation(self, signal: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Check 6: Would adding this position exceed correlation limits?

        Returns:
            (True, "") if within limits, (False, reason) if exceeded.
        """
        symbol = signal.get("symbol", "")
        if not symbol:
            return True, ""  # No symbol to check

        try:
            allowed, correlated = self._correlation_checker.check_new_position(symbol)
            if not allowed:
                return False, (
                    f"Correlation limit: {symbol} correlated with "
                    f"{correlated} (max {self._correlation_checker.max_correlated_positions})"
                )
        except Exception as e:
            logger.error("Correlation check error: %s", e)
            # On error, allow the trade (permissive on failure)

        return True, ""

    def _check_risk_reward(self, signal: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Check 7: Does the signal meet the minimum risk:reward ratio?

        Returns:
            (True, "") if R:R meets minimum, (False, reason) if below.
        """
        entry = signal.get("entry") or signal.get("entry_price")
        sl = signal.get("sl")
        tp = signal.get("tp")
        direction = signal.get("direction", "")

        if not entry or not sl or not tp or entry <= 0 or sl <= 0 or tp <= 0:
            return False, "Incomplete signal: missing entry, SL, or TP for R:R check"

        # Calculate risk and reward in price terms
        if direction == "BUY":
            risk = entry - sl
            reward = tp - entry
        elif direction == "SELL":
            risk = sl - entry
            reward = entry - tp
        else:
            return False, f"Invalid direction '{direction}' for R:R check"

        if risk <= 0:
            return False, "Risk (entry-SL distance) is zero or negative"

        if reward <= 0:
            return False, "Reward (entry-TP distance) is zero or negative"

        rr_ratio = reward / risk

        if rr_ratio < self._min_risk_reward:
            return False, (
                f"R:R ratio {rr_ratio:.2f} below minimum {self._min_risk_reward:.1f} "
                f"(risk={risk:.5f} reward={reward:.5f})"
            )

        return True, ""

    # ══════════════════════════════════════════════════════════════
    #  APPROVE / REJECT HELPERS (private)
    # ══════════════════════════════════════════════════════════════

    def _approve(self, signal: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Signal passed all risk checks. Update DB, publish event, log.

        Returns:
            (True, "")
        """
        signal_id = signal.get("signal_id")
        signal_uid = signal.get("uid", "")
        symbol = signal.get("symbol", "")
        direction = signal.get("direction", "")

        with self._lock:
            self._stats["signals_approved"] += 1

        # Calculate position size for the approved signal
        lot_size = self.calculate_position_size(signal)

        # Update signal status in DB
        if signal_id:
            try:
                self._db.update_signal(
                    signal_id,
                    status=SignalStatus.APPROVED.value,
                    approved_at=datetime.utcnow().isoformat(),
                )
            except Exception as e:
                logger.error(
                    "Failed to update signal %d to APPROVED: %s",
                    signal_id, e,
                )

        # Remove from pending in state manager
        if signal_uid:
            self._state.remove_pending_signal(signal_uid)

        # Publish approval event
        approval_data = {
            **signal,
            "lot_size": lot_size,
            "approved_at": datetime.utcnow().isoformat(),
        }
        self._bus.publish_simple(
            EventType.RISK_APPROVED,
            data=approval_data,
            source="risk_engine",
        )

        logger.info(
            "✅ RISK APPROVED: %s %s [%s] lots=%.2f uid=%s",
            direction, symbol, signal.get("strategy", ""),
            lot_size, signal_uid,
        )

        return True, ""

    def _reject(
        self, signal: Dict[str, Any], reason: str, signal_id: Optional[int]
    ) -> Tuple[bool, str]:
        """
        Signal failed a risk check. Update DB, publish event, log.

        Returns:
            (False, reason)
        """
        symbol = signal.get("symbol", "UNKNOWN")
        direction = signal.get("direction", "")
        signal_uid = signal.get("uid", "")

        with self._lock:
            self._stats["signals_rejected"] += 1
            # Track rejection reasons
            reason_key = reason.split(":")[0] if ":" in reason else reason[:50]
            self._stats["rejection_reasons"][reason_key] = (
                self._stats["rejection_reasons"].get(reason_key, 0) + 1
            )

        # Update signal status in DB
        if signal_id:
            try:
                self._db.update_signal(
                    signal_id,
                    status=SignalStatus.REJECTED.value,
                    rejection_reason=reason,
                )
            except Exception as e:
                logger.error(
                    "Failed to update signal %d to REJECTED: %s",
                    signal_id, e,
                )

        # Remove from pending in state manager
        if signal_uid:
            self._state.remove_pending_signal(signal_uid)

        # Log risk event to DB
        try:
            self._db.insert_risk_event(
                event_type="signal_rejected",
                severity="MEDIUM",
                message=reason,
                data={
                    "signal_uid": signal_uid,
                    "signal_id": signal_id,
                    "symbol": symbol,
                    "direction": direction,
                    "strategy": signal.get("strategy", ""),
                    "reason": reason,
                },
            )
        except Exception as e:
            logger.debug("Failed to log rejection to DB: %s", e)

        # Publish rejection event
        self._bus.publish_simple(
            EventType.RISK_REJECTED,
            data={
                **signal,
                "rejection_reason": reason,
                "rejected_at": datetime.utcnow().isoformat(),
            },
            source="risk_engine",
        )

        logger.warning(
            "❌ RISK REJECTED: %s %s [%s] — %s uid=%s",
            direction, symbol, signal.get("strategy", ""),
            reason, signal_uid,
        )

        return False, reason

    # ══════════════════════════════════════════════════════════════
    #  UTILITY HELPERS (private)
    # ══════════════════════════════════════════════════════════════

    def _get_account_equity(self) -> float:
        """
        Get current account equity.

        Tries MT5 first, falls back to state manager / 0.

        Returns:
            Account equity as float.
        """
        try:
            from trading.broker.mt5_connector import get_mt5_connector
            mt5 = get_mt5_connector()
            if mt5.is_connected():
                account = mt5.get_account_info()
                if account and account.get("equity", 0) > 0:
                    return float(account["equity"])
        except Exception as e:
            logger.debug("Failed to get equity from MT5: %s", e)

        # Fallback: use drawdown guard's current equity
        dd_equity = self._drawdown_guard.current_equity
        if dd_equity > 0:
            return dd_equity

        return 0.0

    def _get_pip_value(self, symbol: str) -> Optional[float]:
        """
        Get the pip value per standard lot for a symbol from MT5.

        Returns:
            Pip value in account currency per lot, or None if unavailable.
        """
        try:
            from trading.broker.mt5_connector import get_mt5_connector
            mt5 = get_mt5_connector()
            if mt5.is_connected():
                symbol_info = mt5.get_symbol_info(symbol)
                if symbol_info:
                    # MT5 symbol_info has trade_tick_value and trade_tick_size
                    tick_value = symbol_info.get("trade_tick_value", 0)
                    tick_size = symbol_info.get("trade_tick_size", 0)
                    if tick_size and tick_size > 0 and tick_value:
                        pip_size = self._get_pip_size(symbol)
                        pip_value = (tick_value / tick_size) * pip_size
                        return float(pip_value)
        except Exception as e:
            logger.debug("Failed to get pip value from MT5 for %s: %s", symbol, e)

        return None

    @staticmethod
    def _get_pip_size(symbol: str) -> float:
        """
        Determine the pip size for a symbol.

        For most forex pairs: 0.0001 (4th decimal)
        For JPY pairs: 0.01 (2nd decimal)
        For XAUUSD: 0.01

        Args:
            symbol: Trading symbol string.

        Returns:
            Pip size as float.
        """
        symbol = symbol.upper()
        if "JPY" in symbol:
            return 0.01
        if "XAU" in symbol or "XAG" in symbol:
            return 0.01
        return 0.0001


# ─── Global singleton accessor ────────────────────────────────────
def get_risk_engine() -> RiskEngine:
    return RiskEngine()
