# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Daily Loss Guard

Monitors intra-day P&L and enforces maximum daily loss limits.
When the daily loss exceeds the configured threshold, risk is halted
until the next trading day.

This is a service class used BY the RiskEngine — NOT a BaseAgent subclass.

Subscriptions:
    PORTFOLIO_DAILY_LOSS -> update daily P&L and check loss limit
    MARKET_SESSION_OPEN  -> auto-reset at start of new trading day

Published Events:
    RISK_LIMIT_BREACHED -> when daily loss exceeds max threshold
    RISK_WARNING        -> when daily loss approaches threshold
"""

import logging
import threading
from datetime import datetime
from typing import Optional

from core.config import get_config
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class DailyLossGuard:
    """
    Monitors daily P&L and enforces a maximum daily loss percentage.

    The guard tracks the equity at the start of each trading day and
    compares the current P&L against it. If the daily loss exceeds
    the configured max_daily_loss_pct, the guard reports a breach.

    The daily tracker automatically resets when a new trading day is
    detected or when reset_daily() is called explicitly.

    Usage::

        guard = DailyLossGuard()
        guard.initialize()
        guard.update(daily_pnl=-150.0, account_equity=9850.0)
        if guard.is_breached():
            print(f"Daily loss limit hit! {guard.get_daily_loss_pct():.1f}%")
    """

    _instance: Optional["DailyLossGuard"] = None

    def __new__(cls) -> "DailyLossGuard":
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

        # Daily tracking
        self._daily_start_equity: float = 0.0
        self._daily_pnl: float = 0.0
        self._daily_loss_pct: float = 0.0
        self._current_date: str = ""

        # Thresholds from config
        self._max_daily_loss_pct: float = self._config.risk.max_daily_loss_pct
        self._warning_pct: float = self._max_daily_loss_pct * 0.7  # 70% of max as warning

        # Thread safety
        self._lock = threading.RLock()

        # Breach tracking
        self._breach_count: int = 0
        self._is_breached: bool = False

        logger.info(
            "DailyLossGuard initialized (max=%.1f%%, warning=%.1f%%)",
            self._max_daily_loss_pct, self._warning_pct,
        )

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types and set initial date."""
        self._bus.subscribe(EventType.PORTFOLIO_DAILY_LOSS, self.handle_event)
        self._bus.subscribe(EventType.PORTFOLIO_UPDATE, self.handle_event)
        self._bus.subscribe(EventType.MARKET_SESSION_OPEN, self.handle_event)
        self._current_date = datetime.utcnow().strftime("%Y-%m-%d")
        logger.info("DailyLossGuard subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.PORTFOLIO_DAILY_LOSS, self.handle_event)
        self._bus.unsubscribe(EventType.PORTFOLIO_UPDATE, self.handle_event)
        self._bus.unsubscribe(EventType.MARKET_SESSION_OPEN, self.handle_event)
        logger.info("DailyLossGuard shut down")

    # ─── Core Methods ──────────────────────────────────────────────

    def update(self, daily_pnl: float, account_equity: float) -> None:
        """
        Update the daily loss tracker with current P&L and equity.

        Automatically detects new trading days and resets if needed.
        Publishes warning/breach events if thresholds are crossed.

        Args:
            daily_pnl:      Today's cumulative P&L (negative = loss).
            account_equity:  Current account equity.
        """
        if account_equity <= 0:
            logger.warning(
                "DailyLossGuard: invalid account_equity %.2f", account_equity
            )
            return

        with self._lock:
            # Auto-detect new trading day
            today = datetime.utcnow().strftime("%Y-%m-%d")
            if today != self._current_date:
                logger.info(
                    "New trading day detected: %s (was %s) — resetting daily loss",
                    today, self._current_date,
                )
                self._do_reset(account_equity)
                self._current_date = today

            # Set daily start equity on first update of the day
            if self._daily_start_equity <= 0:
                self._daily_start_equity = account_equity
                logger.info(
                    "Daily start equity set to %.2f", self._daily_start_equity
                )

            # Update daily P&L
            self._daily_pnl = daily_pnl

            # Calculate daily loss percentage
            if self._daily_start_equity > 0:
                self._daily_loss_pct = abs(daily_pnl) / self._daily_start_equity * 100.0
            else:
                self._daily_loss_pct = 0.0

            self._daily_loss_pct = round(self._daily_loss_pct, 4)

            # Only check thresholds if we have a loss (positive pnl is profit)
            if daily_pnl >= 0:
                self._is_breached = False
                logger.debug(
                    "DailyLossGuard: daily_pnl=+%.2f (%.2f%%) — no loss",
                    daily_pnl, self._daily_loss_pct,
                )
                return

            # Check for breach
            was_breached = self._is_breached
            self._is_breached = self._daily_loss_pct >= self._max_daily_loss_pct

            if self._is_breached and not was_breached:
                self._breach_count += 1
                self._on_breach()

            # Warning zone
            elif (
                self._daily_loss_pct >= self._warning_pct
                and self._daily_loss_pct < self._max_daily_loss_pct
            ):
                self._bus.publish_simple(
                    EventType.RISK_WARNING,
                    data={
                        "type": "daily_loss_warning",
                        "daily_loss_pct": round(self._daily_loss_pct, 2),
                        "max_daily_loss_pct": self._max_daily_loss_pct,
                        "daily_pnl": round(daily_pnl, 2),
                        "daily_start_equity": round(self._daily_start_equity, 2),
                        "remaining_loss_pct": round(
                            self._max_daily_loss_pct - self._daily_loss_pct, 2
                        ),
                    },
                    source="daily_loss_guard",
                )
                logger.warning(
                    "Daily loss warning: %.2f%% (max=%.1f%%) pnl=%.2f",
                    self._daily_loss_pct, self._max_daily_loss_pct, daily_pnl,
                )

            logger.debug(
                "DailyLossGuard: pnl=%.2f loss_pct=%.2f%% equity=%.2f",
                daily_pnl, self._daily_loss_pct, account_equity,
            )

    def get_daily_loss_pct(self) -> float:
        """
        Get the current daily loss as a percentage of daily start equity.

        Returns:
            Daily loss percentage (always positive, 0.0 = no loss).
        """
        with self._lock:
            return self._daily_loss_pct

    def is_breached(self) -> bool:
        """
        Check if the daily loss exceeds the maximum allowed.

        Returns:
            True if daily_loss_pct >= max_daily_loss_pct.
        """
        with self._lock:
            return self._is_breached

    def get_remaining_loss(self) -> float:
        """
        Calculate how much more loss (in percentage of daily start equity)
        is allowed today before the daily loss limit is breached.

        Returns:
            Remaining loss percentage. 0.0 or negative if already breached.
        """
        with self._lock:
            remaining = self._max_daily_loss_pct - self._daily_loss_pct
            return round(remaining, 2)

    def reset_daily(self, start_equity: float = 0.0) -> None:
        """
        Reset the daily loss tracker. Typically called at the start
        of a new trading day.

        Args:
            start_equity: The equity to use as the new daily start.
                          If 0, the current equity from state will be used.
        """
        with self._lock:
            if start_equity <= 0:
                start_equity = self._daily_start_equity
            self._do_reset(start_equity)
            self._current_date = datetime.utcnow().strftime("%Y-%m-%d")
            logger.info(
                "DailyLossGuard manually reset (start_equity=%.2f)",
                self._daily_start_equity,
            )

    # ─── Properties ─────────────────────────────────────────────────

    @property
    def daily_start_equity(self) -> float:
        """Return the equity at the start of the current trading day."""
        with self._lock:
            return self._daily_start_equity

    @property
    def daily_pnl(self) -> float:
        """Return the current daily P&L."""
        with self._lock:
            return self._daily_pnl

    @property
    def max_daily_loss_pct(self) -> float:
        """Return the configured maximum daily loss percentage."""
        return self._max_daily_loss_pct

    @property
    def breach_count(self) -> int:
        """Return the total number of daily loss breaches."""
        with self._lock:
            return self._breach_count

    # ─── Event Handler ──────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        PORTFOLIO_DAILY_LOSS: Extract daily P&L and equity, call update().
        PORTFOLIO_UPDATE:     Extract daily_pnl from portfolio summary, call update().
        MARKET_SESSION_OPEN:  Auto-reset for new trading day.
        """
        try:
            if event.type == EventType.PORTFOLIO_DAILY_LOSS:
                daily_pnl = event.data.get("daily_pnl", 0.0)
                pct = event.data.get("pct", 0.0)
                # If pct is provided directly, use it for the loss percentage
                if pct and abs(pct) > 0:
                    with self._lock:
                        self._daily_loss_pct = abs(pct)
                # Get equity from the event or fall back to state manager
                account_equity = event.data.get("account_equity", 0.0)
                if not account_equity:
                    # Try to use portfolio summary from state
                    account_equity = self._state.daily_pnl  # this is pnl, not equity
                    # We need the equity — try using start + pnl
                    account_equity = self._daily_start_equity + daily_pnl
                self.update(daily_pnl, account_equity)

            elif event.type == EventType.PORTFOLIO_UPDATE:
                # PortfolioManager publishes daily_pnl in its summary payload
                daily_pnl = event.data.get("daily_pnl", 0.0)
                account_equity = event.data.get("equity", 0.0)
                if not account_equity:
                    account_equity = self._daily_start_equity + daily_pnl
                self.update(daily_pnl, account_equity)

            elif event.type == EventType.MARKET_SESSION_OPEN:
                session = event.data.get("session", "")
                if session == "active":
                    logger.info("Market session opened — resetting daily loss tracker")
                    self.reset_daily()

        except Exception as e:
            logger.error("DailyLossGuard event handler error: %s", e)

    # ─── Private Helpers ────────────────────────────────────────────

    def _do_reset(self, start_equity: float) -> None:
        """
        Internal reset of all daily tracking state.

        Args:
            start_equity: The equity to use as the new daily start.
        """
        old_pnl = self._daily_pnl
        self._daily_start_equity = max(start_equity, 0.0)
        self._daily_pnl = 0.0
        self._daily_loss_pct = 0.0
        self._is_breached = False
        logger.debug(
            "DailyLossGuard reset: old_pnl=%.2f new_start=%.2f",
            old_pnl, self._daily_start_equity,
        )

    def _on_breach(self) -> None:
        """Handle a daily loss breach: pause risk, publish event, log."""
        self._state.set_risk_paused(
            True,
            reason=(
                f"Daily loss {self._daily_loss_pct:.2f}% "
                f"exceeded limit {self._max_daily_loss_pct:.1f}%"
            ),
        )

        self._bus.publish_simple(
            EventType.RISK_LIMIT_BREACHED,
            data={
                "type": "daily_loss",
                "daily_loss_pct": round(self._daily_loss_pct, 2),
                "max_daily_loss_pct": self._max_daily_loss_pct,
                "daily_pnl": round(self._daily_pnl, 2),
                "daily_start_equity": round(self._daily_start_equity, 2),
                "breach_count": self._breach_count,
            },
            source="daily_loss_guard",
        )

        logger.critical(
            "DAILY LOSS BREACH #%d: %.2f%% (limit=%.1f%%) "
            "pnl=%.2f start_equity=%.2f",
            self._breach_count, self._daily_loss_pct,
            self._max_daily_loss_pct,
            self._daily_pnl, self._daily_start_equity,
        )

    # ─── Status ─────────────────────────────────────────────────────

    def get_status(self) -> dict:
        """Return a status dict for dashboard/reporting."""
        with self._lock:
            return {
                "current_date": self._current_date,
                "daily_start_equity": round(self._daily_start_equity, 2),
                "daily_pnl": round(self._daily_pnl, 2),
                "daily_loss_pct": round(self._daily_loss_pct, 2),
                "max_daily_loss_pct": self._max_daily_loss_pct,
                "remaining_loss_pct": round(
                    self._max_daily_loss_pct - self._daily_loss_pct, 2
                ),
                "is_breached": self._is_breached,
                "breach_count": self._breach_count,
            }


# ─── Global singleton accessor ────────────────────────────────────
def get_daily_loss_guard() -> DailyLossGuard:
    return DailyLossGuard()
