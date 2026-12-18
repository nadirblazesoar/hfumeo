"""
NEXUS AUTO SYSTEM - Signal Engine

Generates, validates, and manages trading signals.
Subscribes to market and strategy events, creates SignalRecords,
persists them to the database, and tracks them in the state manager.
This is a service class used BY agents — NOT a BaseAgent subclass.
"""

import logging
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_config
from core.event_bus import (
    EventBus,
    Event,
    EventType,
    get_event_bus,
)
from core.state_manager import (
    SystemStateManager,
    get_state_manager,
)
from database.models import SignalRecord, SignalStatus
from database.repositories import DatabaseManager

logger = logging.getLogger(__name__)


class SignalEngine:
    """
    Service class that generates, validates, stores, and manages
    trading signals throughout their lifecycle.

    Lifecycle:
        PENDING  -> APPROVED / REJECTED / EXPIRED
        APPROVED -> EXECUTED

    Subscriptions:
        MARKET_CANDLE   - triggers strategy evaluation
        STRATEGY_ENABLED - activates strategy signal generation

    Usage::

        signal_engine = SignalEngine()
        signal_engine.initialize()

        signal = signal_engine.generate_signal(
            strategy_name="trend_follow",
            symbol="EURUSD",
            direction="BUY",
            entry=1.0850,
            sl=1.0800,
            tp=1.0950,
            timeframe="H1",
            confidence=0.75,
        )
    """

    _instance: Optional["SignalEngine"] = None

    def __new__(cls) -> "SignalEngine":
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

        # In-memory tracking of active signals
        self._active_signals: Dict[str, SignalRecord] = {}  # signal_id -> record

        logger.info("SignalEngine initialized")

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.MARKET_CANDLE, self._handle_event)
        self._bus.subscribe(EventType.STRATEGY_ENABLED, self._handle_event)
        self._bus.subscribe(EventType.STRATEGY_DISABLED, self._handle_event)
        logger.info("SignalEngine subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events and clean up."""
        self._bus.unsubscribe(EventType.MARKET_CANDLE, self._handle_event)
        self._bus.unsubscribe(EventType.STRATEGY_ENABLED, self._handle_event)
        self._bus.unsubscribe(EventType.STRATEGY_DISABLED, self._handle_event)
        self._active_signals.clear()
        logger.info("SignalEngine shut down")

    # ─── Signal Generation ───────────────────────────────────────

    def generate_signal(
        self,
        strategy_name: str,
        symbol: str,
        direction: str,
        entry: Optional[float],
        sl: Optional[float],
        tp: Optional[float],
        timeframe: str = "H1",
        confidence: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[SignalRecord]:
        """
        Create a new trading signal, validate it, store it in the DB,
        and track it in the state manager.

        Args:
            strategy_name: Name of the strategy generating the signal.
            symbol:         Trading symbol (e.g. "EURUSD").
            direction:      "BUY" or "SELL".
            entry:          Entry price.
            sl:             Stop-loss price.
            tp:             Take-profit price.
            timeframe:      Chart timeframe string.
            confidence:     Signal confidence score (0.0 to 1.0).
            metadata:       Optional extra data attached to the signal.

        Returns:
            SignalRecord if created successfully, None if validation failed.
        """
        # Normalize direction
        direction = direction.upper()
        if direction not in ("BUY", "SELL"):
            logger.error("Invalid direction '%s' — signal rejected", direction)
            return None

        # Build signal record
        signal = SignalRecord(
            symbol=symbol,
            direction=direction,
            entry_price=entry,
            sl=sl,
            tp=tp,
            strategy=strategy_name,
            timeframe=timeframe,
            confidence=max(0.0, min(1.0, confidence)),
            status=SignalStatus.PENDING.value,
            created_at=datetime.utcnow().isoformat(),
        )

        # Validate
        is_valid, reason = self.validate_signal(signal)
        if not is_valid:
            logger.warning(
                "Signal rejected for %s %s [%s]: %s",
                symbol, direction, strategy_name, reason,
            )
            signal.status = SignalStatus.REJECTED.value
            signal.rejection_reason = reason
            self._store_signal(signal)
            return None

        # Persist to database
        signal_id = self._store_signal(signal)
        if signal_id:
            signal.id = signal_id

        # Generate a unique signal tracking ID
        signal_uid = f"SIG-{signal_id or 0}-{uuid.uuid4().hex[:8]}"

        # Track in state manager
        signal_data = {
            "signal_id": signal_id,
            "uid": signal_uid,
            "symbol": signal.symbol,
            "direction": signal.direction,
            "entry": signal.entry_price,
            "sl": signal.sl,
            "tp": signal.tp,
            "strategy": signal.strategy,
            "timeframe": signal.timeframe,
            "confidence": signal.confidence,
            "created_at": signal.created_at,
            "metadata": metadata or {},
        }
        self._state.add_pending_signal(signal_uid, signal_data)

        # Track locally
        signal.uid = signal_uid  # type: ignore[attr-defined]
        self._active_signals[signal_uid] = signal

        # Publish signal generated event
        self._bus.publish_simple(
            EventType.SIGNAL_GENERATED,
            data=signal_data,
            source="signal_engine",
        )

        logger.info(
            "Signal generated: %s %s %s [%s] conf=%.2f uid=%s",
            direction, symbol, strategy_name, timeframe,
            confidence, signal_uid,
        )
        return signal

    # ─── Signal Validation ─────────────────────────────────────────

    def validate_signal(self, signal: SignalRecord) -> Tuple[bool, str]:
        """
        Validate a signal's SL/TP and other criteria.

        Checks:
        - Entry price is provided
        - SL and TP are provided
        - SL is on the correct side of entry
        - TP is on the correct side of entry
        - Minimum risk:reward ratio is met
        - Confidence is above minimum threshold

        Returns:
            (is_valid, reason_string)
        """
        if signal.entry_price is None or signal.entry_price <= 0:
            return False, "Entry price must be a positive number"

        if signal.sl is None or signal.sl <= 0:
            return False, "Stop-loss must be provided and positive"

        if signal.tp is None or signal.tp <= 0:
            return False, "Take-profit must be provided and positive"

        entry = signal.entry_price
        sl = signal.sl
        tp = signal.tp

        if signal.direction == "BUY":
            # For BUY: SL should be below entry, TP should be above entry
            if sl >= entry:
                return False, f"BUY SL ({sl}) must be below entry ({entry})"
            if tp <= entry:
                return False, f"BUY TP ({tp}) must be above entry ({entry})"
            risk_pips = entry - sl
            reward_pips = tp - entry
        else:  # SELL
            # For SELL: SL should be above entry, TP should be below entry
            if sl <= entry:
                return False, f"SELL SL ({sl}) must be above entry ({entry})"
            if tp >= entry:
                return False, f"SELL TP ({tp}) must be below entry ({entry})"
            risk_pips = sl - entry
            reward_pips = entry - tp

        # Check minimum R:R
        min_rr = self._config.risk.min_risk_reward
        if risk_pips > 0:
            rr_ratio = reward_pips / risk_pips
            if rr_ratio < min_rr:
                return False, (
                    f"R:R ratio {rr_ratio:.2f} below minimum {min_rr}"
                )
        else:
            return False, "Risk (entry-SL distance) cannot be zero"

        # Check minimum confidence
        if signal.confidence < 0.3:
            return False, (
                f"Confidence {signal.confidence:.2f} below minimum 0.30"
            )

        return True, ""

    # ─── Signal Expiry ─────────────────────────────────────────────

    def expire_signal(self, signal_uid: str, reason: str = "") -> bool:
        """
        Mark a signal as expired.

        Args:
            signal_uid: Unique signal identifier.
            reason:     Reason for expiry.

        Returns:
            True if the signal was found and expired.
        """
        signal = self._active_signals.get(signal_uid)
        if signal is None:
            logger.warning("Cannot expire unknown signal: %s", signal_uid)
            return False

        signal.status = SignalStatus.EXPIRED.value
        signal.expired_at = datetime.utcnow().isoformat()
        signal.rejection_reason = reason or "Signal expired"

        # Update DB if signal has a database ID
        if signal.id is not None:
            try:
                self._db.update_signal(
                    signal.id,
                    status=SignalStatus.EXPIRED.value,
                    expired_at=signal.expired_at,
                    rejection_reason=signal.rejection_reason,
                )
            except Exception as e:
                logger.error("Failed to update expired signal %d: %s", signal.id, e)

        # Remove from tracking
        self._active_signals.pop(signal_uid, None)
        self._state.remove_pending_signal(signal_uid)

        # Publish expiry event
        self._bus.publish_simple(
            EventType.SIGNAL_EXPIRED,
            data={
                "signal_uid": signal_uid,
                "signal_id": signal.id,
                "symbol": signal.symbol,
                "strategy": signal.strategy,
                "reason": reason,
            },
            source="signal_engine",
        )

        logger.info("Signal expired: %s [%s] — %s", signal_uid, signal.symbol, reason)
        return True

    # ─── Signal Storage ─────────────────────────────────────────────

    def _store_signal(self, signal: SignalRecord) -> Optional[int]:
        """
        Persist a signal to the database.

        Returns:
            The database row ID if successful, None otherwise.
        """
        try:
            signal_id = self._db.insert_signal(
                symbol=signal.symbol,
                direction=signal.direction,
                entry_price=signal.entry_price,
                sl=signal.sl,
                tp=signal.tp,
                strategy=signal.strategy,
                timeframe=signal.timeframe,
                confidence=signal.confidence,
                status=signal.status,
                created_at=signal.created_at,
                rejection_reason=signal.rejection_reason,
            )
            return signal_id
        except Exception as e:
            logger.error("Failed to store signal to DB: %s", e)
            return None

    def store_signal(self, signal: SignalRecord) -> Optional[int]:
        """
        Public interface for persisting a signal to the database.

        Returns:
            The database row ID if successful, None otherwise.
        """
        return self._store_signal(signal)

    # ─── Active Signals ───────────────────────────────────────────

    def get_active_signals(self) -> List[Dict[str, Any]]:
        """
        Return all currently active (PENDING) signals.

        Returns:
            List of signal data dicts.
        """
        return list(self._state.pending_signals.values())

    def get_active_signal_count(self) -> int:
        """Return the number of active (PENDING) signals."""
        return len(self._active_signals)

    # ─── Signal Cleanup ─────────────────────────────────────────────

    def cleanup_expired_signals(self, max_age_seconds: int = 3600) -> int:
        """
        Expire signals that have been pending for too long.

        Args:
            max_age_seconds: Maximum age before a signal is expired.

        Returns:
            Number of signals expired.
        """
        now = datetime.utcnow()
        expired_count = 0

        to_expire: List[str] = []
        for uid, signal in list(self._active_signals.items()):
            if signal.status != SignalStatus.PENDING.value:
                to_expire.append(uid)
                continue

            try:
                created = datetime.fromisoformat(signal.created_at or "")
                age = (now - created).total_seconds()
                if age > max_age_seconds:
                    to_expire.append(uid)
            except (ValueError, TypeError):
                to_expire.append(uid)

        for uid in to_expire:
            if self.expire_signal(uid, reason="Timed out (auto-expiry)"):
                expired_count += 1

        if expired_count > 0:
            logger.info("Auto-expired %d stale signals", expired_count)

        return expired_count

    # ─── Event Handler ──────────────────────────────────────────────

    def _handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        MARKET_CANDLE:    Log and optionally trigger strategy check.
        STRATEGY_ENABLED: Activate strategy in state manager.
        STRATEGY_DISABLED: Log strategy deactivation.
        """
        try:
            if event.type == EventType.MARKET_CANDLE:
                data = event.data
                symbol = data.get("symbol", "")
                timeframe = data.get("timeframe", "")
                logger.debug(
                    "Market candle received: %s %s — checking active strategies",
                    symbol, timeframe,
                )
                # Active strategy evaluation is handled by strategy agents
                # This handler simply acknowledges the event for logging
                self._on_market_candle(data)

            elif event.type == EventType.STRATEGY_ENABLED:
                strategy_name = event.data.get("strategy", "")
                symbols = event.data.get("symbols", [])
                logger.info(
                    "Strategy enabled: %s (symbols=%s)",
                    strategy_name, symbols,
                )
                # Update state manager
                self._state.add_active_symbol(symbols)  # type: ignore[arg-type]

            elif event.type == EventType.STRATEGY_DISABLED:
                strategy_name = event.data.get("strategy", "")
                logger.info("Strategy disabled: %s", strategy_name)

        except Exception as e:
            logger.error("SignalEngine event handler error: %s", e)

    def _on_market_candle(self, data: Dict[str, Any]) -> None:
        """
        Process a market candle event.
        Performs housekeeping: cleanup expired signals.

        This is a hook for future strategy evaluation triggers.
        Currently performs signal housekeeping.
        """
        # Cleanup old signals on each candle
        try:
            self.cleanup_expired_signals(max_age_seconds=3600)
        except Exception as e:
            logger.debug("Signal cleanup on candle failed: %s", e)


# ─── Global singleton accessor ────────────────────────────────────

def get_signal_engine() -> SignalEngine:
    return SignalEngine()
