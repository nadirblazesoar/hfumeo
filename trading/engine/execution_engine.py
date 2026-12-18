# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Execution Engine

Executes approved trades through the MT5 broker connector.
Processes RISK_APPROVED events to place orders, manages retries,
validates slippage, and publishes execution lifecycle events.

**CRITICAL ARCHITECTURAL RULE**: This engine NEVER executes a trade
without an explicit RISK_APPROVED event. All signals must pass through
the risk engine first.
"""

import logging
import time
from datetime import datetime
from typing import Any, Dict, Optional

from core.config import get_config
from core.event_bus import (
    EventBus,
    Event,
    EventType,
    get_event_bus,
)
from core.state_manager import (
    SystemPhase,
    SystemStateManager,
    get_state_manager,
)
from database.models import SignalStatus
from database.repositories import DatabaseManager
from trading.broker.mt5_connector import MT5Connector, get_mt5_connector

logger = logging.getLogger(__name__)


class ExecutionEngine:
    """
    Service class responsible for executing trades that have been
    approved by the risk engine.

    Subscriptions:
        RISK_APPROVED     -> triggers execute_signal()

    Published Events:
        EXECUTION_FILLED   -> order successfully placed
        EXECUTION_FAILED   -> order placement failed
        POSITION_OPENED    -> new position confirmed in MT5

    Usage::

        engine = ExecutionEngine()
        engine.initialize()
        # Events arrive via event bus; no direct calls needed
    """

    _instance: Optional["ExecutionEngine"] = None

    def __new__(cls) -> "ExecutionEngine":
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
        self._mt5: MT5Connector = get_mt5_connector()

        # Execution statistics
        self._stats: Dict[str, int] = {
            "total_executed": 0,
            "total_failed": 0,
            "total_retried": 0,
        }

        logger.info("ExecutionEngine initialized")

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.RISK_APPROVED, self._handle_event)
        logger.info("ExecutionEngine subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.RISK_APPROVED, self._handle_event)
        logger.info("ExecutionEngine shut down")

    # ─── Pre-Execution Validation ─────────────────────────────────

    def _pre_validate(self, signal_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Validate all pre-conditions before executing a signal.

        Returns None if validation passes, or a rejection dict if it fails.
        """
        # 1. Emergency stop check
        if self._state.risk_paused:
            logger.error("REJECTED: System emergency stop is active (risk_paused)")
            return {
                "success": False,
                "error": "REJECTED: System emergency stop is active",
                "rejection_reason": "System emergency stop is active",
            }

        # 2. System phase check (only RUNNING phase allowed for live trading)
        is_paper_mode = self._config.trading.paper_trading or self._config.mt5.demo
        if not is_paper_mode and self._state.phase != SystemPhase.RUNNING:
            logger.error(
                "REJECTED: System phase is %s, expected RUNNING for live trading",
                self._state.phase,
            )
            return {
                "success": False,
                "error": f"REJECTED: System phase {self._state.phase} is not RUNNING",
                "rejection_reason": f"System phase {self._state.phase} is not RUNNING",
            }

        # 3. MT5 connection check (skip for paper mode)
        if not is_paper_mode and not self._mt5.is_connected():
            logger.error("REJECTED: MT5 is not connected")
            return {
                "success": False,
                "error": "REJECTED: MT5 is not connected",
                "rejection_reason": "MT5 is not connected",
            }

        # 4. Signal direction validity
        direction = signal_data.get("direction", "")
        if direction not in ("BUY", "SELL"):
            logger.error("REJECTED: Invalid direction '%s'", direction)
            return {
                "success": False,
                "error": f"REJECTED: Invalid direction '{direction}'",
                "rejection_reason": f"Invalid direction '{direction}'",
            }

        # 5. SL validation
        sl = signal_data.get("sl")
        if sl is None or sl <= 0:
            logger.error("REJECTED: Invalid stop-loss (sl=%s)", sl)
            return {
                "success": False,
                "error": f"REJECTED: Invalid stop-loss (sl={sl})",
                "rejection_reason": f"Invalid stop-loss (sl={sl})",
            }

        # 6. TP validation
        tp = signal_data.get("tp")
        if tp is None or tp <= 0:
            logger.error("REJECTED: Invalid take-profit (tp=%s)", tp)
            return {
                "success": False,
                "error": f"REJECTED: Invalid take-profit (tp={tp})",
                "rejection_reason": f"Invalid take-profit (tp={tp})",
            }

        # 7. Volume validation
        volume = signal_data.get("volume", 0)
        if volume <= 0 or volume > 100:
            logger.error("REJECTED: Invalid volume (volume=%s)", volume)
            return {
                "success": False,
                "error": f"REJECTED: Invalid volume (volume={volume})",
                "rejection_reason": f"Invalid volume (volume={volume})",
            }

        # 8. Exposure check
        if self._state.open_position_count >= self._config.risk.max_open_positions:
            logger.error(
                "REJECTED: Max open positions reached (%d/%d)",
                self._state.open_position_count,
                self._config.risk.max_open_positions,
            )
            return {
                "success": False,
                "error": (
                    f"REJECTED: Max open positions reached "
                    f"({self._state.open_position_count}/{self._config.risk.max_open_positions})"
                ),
                "rejection_reason": "Max open positions reached",
            }

        # 9. Missing signal_id check
        signal_id = signal_data.get("signal_id")
        if not signal_id:
            logger.error("REJECTED: Missing signal_id")
            return {
                "success": False,
                "error": "REJECTED: Missing signal_id",
                "rejection_reason": "Missing signal_id",
            }

        # 10. Expired approval check
        approved_at = signal_data.get("approved_at")
        if approved_at:
            try:
                approved_time = datetime.fromisoformat(approved_at)
                age_seconds = (datetime.utcnow() - approved_time).total_seconds()
                if age_seconds > 60:
                    logger.error(
                        "REJECTED: Approval expired %.1f seconds ago (>60s)",
                        age_seconds,
                    )
                    return {
                        "success": False,
                        "error": (
                            f"REJECTED: Approval expired {age_seconds:.1f}s ago (>60s)"
                        ),
                        "rejection_reason": "Approval expired",
                    }
            except (ValueError, TypeError):
                pass  # If we can't parse it, let it through to other checks

        # All checks passed
        return None

    # ─── Execute Signal ───────────────────────────────────────────

    def execute_signal(self, signal_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute a risk-approved trading signal.

        Args:
            signal_data: Dict containing signal details:
                - symbol, direction, entry, sl, tp
                - volume (computed by risk engine)
                - strategy, confidence
                - signal_id (DB id)
                - signal_uid (tracking id)

        Returns:
            Dict with execution result: success, ticket, price,
            volume, error, etc.
        """
        # Pre-execution validation
        rejection = self._pre_validate(signal_data)
        if rejection is not None:
            self._stats["total_failed"] += 1
            self._bus.publish_simple(
                EventType.EXECUTION_FAILED,
                data={
                    "signal_id": signal_data.get("signal_id"),
                    "signal_uid": signal_data.get("signal_uid", ""),
                    "symbol": signal_data.get("symbol", ""),
                    "direction": signal_data.get("direction", ""),
                    "volume": signal_data.get("volume", 0),
                    "error": rejection.get("rejection_reason", ""),
                    "attempts": 0,
                },
                source="execution_engine",
            )
            return rejection

        symbol = signal_data.get("symbol", "")
        direction = signal_data.get("direction", "BUY")
        volume = signal_data.get("volume", 0.01)
        sl = signal_data.get("sl")
        tp = signal_data.get("tp")
        strategy = signal_data.get("strategy", "")
        signal_id = signal_data.get("signal_id")
        signal_uid = signal_data.get("signal_uid", "")

        logger.info(
            "Executing signal: %s %s vol=%.2f sl=%.5f tp=%.5f [%s]",
            direction, symbol, volume, sl, tp, strategy,
        )

        # Build order comment
        comment = f"{self._config.trading.comment_prefix}-{strategy}"
        magic = self._config.trading.magic_number

        # Retry logic
        max_attempts = self._config.trading.retry_attempts
        retry_delay = self._config.trading.retry_delay_sec
        last_error = ""

        for attempt in range(1, max_attempts + 1):
            try:
                result = self._place_order(
                    symbol=symbol,
                    volume=volume,
                    order_type=direction,
                    price=None,  # market order
                    sl=sl,
                    tp=tp,
                    comment=comment,
                    magic=magic,
                )

                if result.get("success", False):
                    # Success — update stats and DB
                    self._stats["total_executed"] += 1
                    ticket = result.get("ticket", 0)
                    fill_price = result.get("price", 0.0)

                    # Slippage check
                    expected_price = signal_data.get("entry")
                    slippage_pips = self._calculate_slippage(
                        expected_price, fill_price, symbol,
                    )
                    if slippage_pips > self._config.trading.max_slippage_pips:
                        logger.warning(
                            "High slippage detected: %.1f pips for %s (max=%.1f)",
                            slippage_pips, symbol,
                            self._config.trading.max_slippage_pips,
                        )

                    # Update signal status to EXECUTED
                    self._update_signal_executed(signal_id, signal_uid)

                    # Publish events
                    execution_data = {
                        **result,
                        "signal_id": signal_id,
                        "signal_uid": signal_uid,
                        "symbol": symbol,
                        "direction": direction,
                        "volume": volume,
                        "strategy": strategy,
                        "slippage_pips": slippage_pips,
                    }

                    self._bus.publish_simple(
                        EventType.EXECUTION_FILLED,
                        data=execution_data,
                        source="execution_engine",
                    )

                    self._bus.publish_simple(
                        EventType.POSITION_OPENED,
                        data={
                            "ticket": ticket,
                            "symbol": symbol,
                            "direction": direction,
                            "volume": volume,
                            "price_open": fill_price,
                            "sl": sl,
                            "tp": tp,
                            "strategy": strategy,
                            "magic": magic,
                            "comment": comment,
                            "signal_uid": signal_uid,
                        },
                        source="execution_engine",
                    )

                    logger.info(
                        "Execution filled: ticket=%d %s %s vol=%.2f @ %.5f "
                        "slippage=%.1f pips",
                        ticket, symbol, direction, volume, fill_price,
                        slippage_pips,
                    )

                    return {
                        "success": True,
                        "ticket": ticket,
                        "price": fill_price,
                        "volume": volume,
                        "slippage_pips": slippage_pips,
                        "attempt": attempt,
                    }

                else:
                    last_error = result.get("error_msg", "Unknown error")
                    logger.warning(
                        "Execution attempt %d/%d failed for %s %s: %s",
                        attempt, max_attempts, symbol, direction, last_error,
                    )

                    # Don't retry on certain permanent errors
                    error_code = result.get("error_code", -1)
                    if error_code in (10004, 10006, 10007, 10011, 10015):
                        # Invalid stops, invalid volume, invalid price, no money, etc.
                        logger.error(
                            "Permanent error (code=%d) — aborting retries: %s",
                            error_code, last_error,
                        )
                        break

                    if attempt < max_attempts:
                        time.sleep(retry_delay)
                        self._stats["total_retried"] += 1

            except Exception as e:
                last_error = str(e)
                logger.error(
                    "Execution exception (attempt %d/%d) for %s %s: %s",
                    attempt, max_attempts, symbol, direction, e,
                )
                if attempt < max_attempts:
                    time.sleep(retry_delay)
                    self._stats["total_retried"] += 1

        # All attempts failed
        self._stats["total_failed"] += 1

        self._bus.publish_simple(
            EventType.EXECUTION_FAILED,
            data={
                "signal_id": signal_id,
                "signal_uid": signal_uid,
                "symbol": symbol,
                "direction": direction,
                "volume": volume,
                "error": last_error,
                "attempts": max_attempts,
            },
            source="execution_engine",
        )

        logger.error(
            "Execution failed after %d attempts: %s %s — %s",
            max_attempts, symbol, direction, last_error,
        )

        return {
            "success": False,
            "ticket": 0,
            "error": last_error,
            "attempts": max_attempts,
        }

    # ─── Execute Close ────────────────────────────────────────────

    def execute_close(self, ticket: int, reason: str = "") -> bool:
        """
        Close an open position.

        Args:
            ticket: MT5 position ticket.
            reason: Reason for closing (e.g. "SL hit", "TP hit", "manual").

        Returns:
            True if the position was closed.
        """
        logger.info("Closing position: ticket=%d reason=%s", ticket, reason)

        success = self._mt5.order_close(ticket)

        if success:
            self._bus.publish_simple(
                EventType.POSITION_CLOSED,
                data={
                    "ticket": ticket,
                    "reason": reason,
                },
                source="execution_engine",
            )
            logger.info("Position closed successfully: ticket=%d", ticket)
        else:
            logger.error("Failed to close position: ticket=%d", ticket)

        return success

    # ─── Execute Modify ────────────────────────────────────────────

    def execute_modify(
        self,
        ticket: int,
        new_sl: Optional[float] = None,
        new_tp: Optional[float] = None,
    ) -> bool:
        """
        Modify SL/TP of an open position.

        Args:
            ticket: MT5 position ticket.
            new_sl: New stop-loss price.
            new_tp: New take-profit price.

        Returns:
            True if modification succeeded.
        """
        logger.info(
            "Modifying position: ticket=%d sl=%s tp=%s",
            ticket, new_sl, new_tp,
        )

        success = self._mt5.order_modify(ticket, sl=new_sl, tp=new_tp)

        if success:
            self._bus.publish_simple(
                EventType.POSITION_MODIFIED,
                data={
                    "ticket": ticket,
                    "new_sl": new_sl,
                    "new_tp": new_tp,
                },
                source="execution_engine",
            )
            logger.info(
                "Position modified: ticket=%d sl=%s tp=%s",
                ticket, new_sl, new_tp,
            )
        else:
            logger.error(
                "Failed to modify position: ticket=%d sl=%s tp=%s",
                ticket, new_sl, new_tp,
            )

        return success

    # ─── Place Order (Internal) ────────────────────────────────────

    def _place_order(
        self,
        symbol: str,
        volume: float,
        order_type: str,
        price: Optional[float],
        sl: Optional[float],
        tp: Optional[float],
        comment: str,
        magic: int,
    ) -> Dict[str, Any]:
        """
        Send an order to MT5 via the connector.

        Returns:
            Dict with: success, ticket, price, error_code, error_msg.
        """
        return self._mt5.order_send(
            symbol=symbol,
            volume=volume,
            order_type=order_type,
            price=price,
            sl=sl,
            tp=tp,
            comment=comment,
            magic=magic,
        )

    # ─── Slippage Calculation ──────────────────────────────────────

    def _calculate_slippage(
        self,
        expected_price: Optional[float],
        actual_price: float,
        symbol: str,
    ) -> float:
        """
        Calculate slippage in pips between expected and actual price.

        Args:
            expected_price: The signal's expected entry price.
            actual_price:   The actual fill price.
            symbol:         Trading symbol.

        Returns:
            Absolute slippage in pips (0.0 if cannot compute).
        """
        if expected_price is None or expected_price <= 0:
            return 0.0

        try:
            info = self._mt5.get_symbol_info(symbol)
            point = info.get("point", 0.00001)
            if point <= 0:
                return 0.0

            return abs(actual_price - expected_price) / point
        except Exception:
            return 0.0

    # ─── Signal Status Update ─────────────────────────────────────

    def _update_signal_executed(
        self,
        signal_id: Optional[int],
        signal_uid: Optional[str],
    ) -> None:
        """Update signal status to EXECUTED in DB and state."""
        if signal_id:
            try:
                self._db.update_signal(
                    signal_id,
                    status=SignalStatus.EXECUTED.value,
                    executed_at=datetime.utcnow().isoformat(),
                )
            except Exception as e:
                logger.error("Failed to update signal %s to EXECUTED: %s", signal_id, e)

        if signal_uid:
            self._state.remove_pending_signal(signal_uid)

    # ─── Event Handler ─────────────────────────────────────────────

    def _handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        RISK_APPROVED:     Extract signal data and execute.
        EXECUTION_REQUEST: Blocked — logs rejection and publishes EXECUTION_FAILED.
        """
        try:
            if event.type == EventType.RISK_APPROVED:
                signal_data = event.data
                # Verify this is a legitimate risk-approved signal
                signal_uid = signal_data.get("signal_uid", "")
                if not signal_uid:
                    logger.error(
                        "RISK_APPROVED event missing signal_uid — ignoring"
                    )
                    return

                # ARCHITECTURAL RULE: Only execute on RISK_APPROVED
                logger.info(
                    "RISK_APPROVED received for signal: %s — executing",
                    signal_uid,
                )
                self.execute_signal(signal_data)

            elif event.type == EventType.EXECUTION_REQUEST:
                # SECURITY: EXECUTION_REQUEST is blocked to prevent risk bypass.
                # All trades must go through RISK_APPROVED.
                logger.error(
                    "EXECUTION_REQUEST from %s — REJECTED: direct execution is "
                    "not permitted. All trades must be approved by the risk engine.",
                    event.source,
                )
                self._bus.publish_simple(
                    EventType.EXECUTION_FAILED,
                    data={
                        "signal_id": (event.data or {}).get("signal_id"),
                        "signal_uid": (event.data or {}).get("signal_uid", ""),
                        "error": "Direct EXECUTION_REQUEST is not permitted",
                        "attempts": 0,
                    },
                    source="execution_engine",
                )

        except Exception as e:
            logger.error("ExecutionEngine event handler error: %s", e)
            self._state.record_error("execution_engine", str(e))

    # ─── Statistics ───────────────────────────────────────────────

    def get_stats(self) -> Dict[str, int]:
        """Return execution engine statistics."""
        return dict(self._stats)


# ─── Global singleton accessor ────────────────────────────────────

def get_execution_engine() -> ExecutionEngine:
    return ExecutionEngine()
