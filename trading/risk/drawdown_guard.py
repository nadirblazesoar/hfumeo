# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Drawdown Guard

Monitors peak equity and enforces maximum drawdown limits.
When drawdown exceeds the configured threshold, risk is halted.

This is a service class used BY the RiskEngine — NOT a BaseAgent subclass.

Subscriptions:
    PORTFOLIO_UPDATE -> update peak equity and check drawdown

Published Events:
    RISK_LIMIT_BREACHED -> when drawdown exceeds max threshold
    RISK_WARNING        -> when drawdown approaches threshold
"""

import logging
import threading
from typing import Optional

from core.config import get_config
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class DrawdownGuard:
    """
    Monitors equity drawdown from peak and enforces a maximum drawdown limit.

    The guard tracks the highest equity ever seen (peak) and calculates
    the current drawdown as a percentage decline from that peak.
    If drawdown exceeds the configured max_drawdown_pct, the guard
    reports a breach, which the RiskEngine uses to halt new trades.

    Usage::

        guard = DrawdownGuard()
        guard.initialize()
        guard.update(equity=9500.0)
        if guard.is_breached():
            print(f"Breach! {guard.get_drawdown_pct():.1f}% drawdown")
    """

    _instance: Optional["DrawdownGuard"] = None

    def __new__(cls) -> "DrawdownGuard":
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

        # Drawdown tracking
        self._peak_equity: float = 0.0
        self._current_equity: float = 0.0
        self._current_drawdown_pct: float = 0.0

        # Thresholds from config
        self._max_drawdown_pct: float = self._config.risk.max_drawdown_pct
        self._warning_pct: float = self._max_drawdown_pct * 0.7  # 70% of max as warning

        # Thread safety
        self._lock = threading.RLock()

        # Breach tracking
        self._breach_count: int = 0
        self._is_breached: bool = False

        logger.info(
            "DrawdownGuard initialized (max=%.1f%%, warning=%.1f%%)",
            self._max_drawdown_pct, self._warning_pct,
        )

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.PORTFOLIO_UPDATE, self.handle_event)
        logger.info("DrawdownGuard subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.PORTFOLIO_UPDATE, self.handle_event)
        logger.info("DrawdownGuard shut down")

    # ─── Core Methods ──────────────────────────────────────────────

    def update(self, equity: float) -> None:
        """
        Update with the current account equity.

        Recalculates peak equity and current drawdown. Publishes
        warning/breach events if thresholds are crossed.

        Args:
            equity: Current account equity value.
        """
        if equity <= 0:
            logger.warning("DrawdownGuard: invalid equity value %.2f", equity)
            return

        with self._lock:
            self._current_equity = equity

            # Update peak equity — only increases, never decreases
            if equity > self._peak_equity:
                old_peak = self._peak_equity
                self._peak_equity = equity
                logger.info(
                    "New peak equity: %.2f (was %.2f)",
                    equity, old_peak,
                )

            # Calculate current drawdown
            self._current_drawdown_pct = self._calculate_drawdown()

            # Sync with state manager
            self._state.update_drawdown(self._current_drawdown_pct)

            # Check for breach
            was_breached = self._is_breached
            self._is_breached = self._current_drawdown_pct >= self._max_drawdown_pct

            if self._is_breached and not was_breached:
                self._breach_count += 1
                self._on_breach()

            # Warning zone (between warning_pct and max_drawdown_pct)
            elif (
                self._current_drawdown_pct >= self._warning_pct
                and self._current_drawdown_pct < self._max_drawdown_pct
            ):
                self._bus.publish_simple(
                    EventType.RISK_WARNING,
                    data={
                        "type": "drawdown_warning",
                        "drawdown_pct": round(self._current_drawdown_pct, 2),
                        "max_drawdown_pct": self._max_drawdown_pct,
                        "peak_equity": round(self._peak_equity, 2),
                        "current_equity": round(self._current_equity, 2),
                    },
                    source="drawdown_guard",
                )
                logger.warning(
                    "Drawdown warning: %.2f%% (max=%.1f%%)",
                    self._current_drawdown_pct, self._max_drawdown_pct,
                )

            logger.debug(
                "DrawdownGuard: equity=%.2f peak=%.2f dd=%.2f%%",
                self._current_equity, self._peak_equity,
                self._current_drawdown_pct,
            )

    def get_drawdown_pct(self) -> float:
        """
        Get the current drawdown percentage.

        Returns:
            Current drawdown as a percentage (0.0 = no drawdown).
        """
        with self._lock:
            return self._current_drawdown_pct

    def is_breached(self) -> bool:
        """
        Check if the current drawdown exceeds the maximum allowed.

        Returns:
            True if drawdown >= max_drawdown_pct.
        """
        with self._lock:
            return self._is_breached

    def get_remaining_drawdown(self) -> float:
        """
        Calculate how much more drawdown (in percentage) is allowed
        before the max drawdown limit is breached.

        Returns:
            Remaining drawdown percentage. 0.0 or negative if already
            in breach.
        """
        with self._lock:
            remaining = self._max_drawdown_pct - self._current_drawdown_pct
            return round(remaining, 2)

    def reset_peak(self) -> None:
        """
        Reset the peak equity to the current equity.

        Typically called after a new equity high is confirmed, or
        when manually resetting the drawdown tracker (e.g., after
        resolving a breach condition).
        """
        with self._lock:
            old_peak = self._peak_equity
            self._peak_equity = self._current_equity
            self._current_drawdown_pct = 0.0
            self._is_breached = False
            self._state.update_drawdown(0.0)
            logger.info(
                "Drawdown peak reset: %.2f -> %.2f",
                old_peak, self._peak_equity,
            )

    # ─── Properties ─────────────────────────────────────────────────

    @property
    def peak_equity(self) -> float:
        """Return the highest equity recorded."""
        with self._lock:
            return self._peak_equity

    @property
    def current_equity(self) -> float:
        """Return the most recently recorded equity."""
        with self._lock:
            return self._current_equity

    @property
    def max_drawdown_pct(self) -> float:
        """Return the configured maximum drawdown percentage."""
        return self._max_drawdown_pct

    @property
    def breach_count(self) -> int:
        """Return the total number of times the drawdown limit was breached."""
        with self._lock:
            return self._breach_count

    # ─── Event Handler ──────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        PORTFOLIO_UPDATE: Extract equity and call update().
        """
        try:
            if event.type == EventType.PORTFOLIO_UPDATE:
                equity = event.data.get("equity", 0.0)
                if equity and equity > 0:
                    self.update(equity)
        except Exception as e:
            logger.error("DrawdownGuard event handler error: %s", e)

    # ─── Private Helpers ────────────────────────────────────────────

    def _calculate_drawdown(self) -> float:
        """
        Calculate drawdown percentage from peak equity.

        Returns:
            Drawdown as a percentage (0.0 to 100.0+).
        """
        if self._peak_equity <= 0:
            return 0.0

        if self._current_equity >= self._peak_equity:
            return 0.0

        dd = ((self._peak_equity - self._current_equity) / self._peak_equity) * 100.0
        return round(dd, 4)

    def _on_breach(self) -> None:
        """Handle a drawdown breach: pause risk, publish event, log."""
        self._state.set_risk_paused(
            True,
            reason=(
                f"Drawdown {self._current_drawdown_pct:.2f}% "
                f"exceeded limit {self._max_drawdown_pct:.1f}%"
            ),
        )

        self._bus.publish_simple(
            EventType.RISK_LIMIT_BREACHED,
            data={
                "type": "max_drawdown",
                "drawdown_pct": round(self._current_drawdown_pct, 2),
                "max_drawdown_pct": self._max_drawdown_pct,
                "peak_equity": round(self._peak_equity, 2),
                "current_equity": round(self._current_equity, 2),
                "breach_count": self._breach_count,
            },
            source="drawdown_guard",
        )

        logger.critical(
            "DRAWDOWN BREACH #%d: %.2f%% (limit=%.1f%%) "
            "equity=%.2f peak=%.2f",
            self._breach_count, self._current_drawdown_pct,
            self._max_drawdown_pct,
            self._current_equity, self._peak_equity,
        )

    # ─── Status ─────────────────────────────────────────────────────

    def get_status(self) -> dict:
        """Return a status dict for dashboard/reporting."""
        with self._lock:
            return {
                "peak_equity": round(self._peak_equity, 2),
                "current_equity": round(self._current_equity, 2),
                "drawdown_pct": round(self._current_drawdown_pct, 2),
                "max_drawdown_pct": self._max_drawdown_pct,
                "remaining_drawdown": round(
                    self._max_drawdown_pct - self._current_drawdown_pct, 2
                ),
                "is_breached": self._is_breached,
                "breach_count": self._breach_count,
            }


# ─── Global singleton accessor ────────────────────────────────────
def get_drawdown_guard() -> DrawdownGuard:
    return DrawdownGuard()
