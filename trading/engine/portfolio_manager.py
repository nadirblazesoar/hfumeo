# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Portfolio Manager

Tracks overall portfolio health including balance, equity, margin,
drawdown, and daily P&L. Provides portfolio summary for the dashboard
and risk engine.

This is a service class used BY agents — NOT a BaseAgent subclass.
"""

import logging
import time
from datetime import datetime, timedelta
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
from database.repositories import DatabaseManager
from trading.broker.mt5_connector import MT5Connector, get_mt5_connector
from trading.engine.position_manager import PositionManager, get_position_manager

logger = logging.getLogger(__name__)


class PortfolioManager:
    """
    Service class that tracks overall portfolio health and metrics.

    Subscriptions:
        POSITION_PNL_UPDATE -> update portfolio equity

    Published Events:
        PORTFOLIO_UPDATE   -> on significant portfolio change
        PORTFOLIO_DRAWDOWN -> when drawdown exceeds warning threshold
        PORTFOLIO_DAILY_LOSS -> when daily loss is significant

    Usage::

        pm = PortfolioManager()
        pm.initialize()
        pm.update_portfolio()
        summary = pm.get_portfolio_summary()
    """

    _instance: Optional["PortfolioManager"] = None

    def __new__(cls) -> "PortfolioManager":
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

        # Cached portfolio data
        self._balance: float = 0.0
        self._equity: float = 0.0
        self._margin_used: float = 0.0
        self._free_margin: float = 0.0
        self._leverage: int = 1
        self._currency: str = "USD"

        # Peak equity tracking for drawdown
        self._peak_equity: float = 0.0
        self._starting_balance: float = 0.0

        # Equity curve history: (timestamp, equity)
        self._equity_curve: List[Tuple[float, float]] = []

        # Daily P&L tracking
        self._last_reset_date: str = ""
        self._daily_pnl: float = 0.0

        # Update interval
        self._last_update_time: float = 0.0
        self._update_interval: float = 10.0

        logger.info("PortfolioManager initialized")

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to events and load initial data."""
        self._bus.subscribe(EventType.POSITION_PNL_UPDATE, self._handle_event)
        self._bus.subscribe(EventType.POSITION_OPENED, self._handle_event)
        self._bus.subscribe(EventType.POSITION_CLOSED, self._handle_event)

        # Load starting balance from equity curve history if available
        try:
            curve = self.get_equity_curve(days=1)
            if curve:
                self._starting_balance = curve[0][1]
                self._peak_equity = self._starting_balance
        except Exception:
            pass

        logger.info("PortfolioManager subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.POSITION_PNL_UPDATE, self._handle_event)
        self._bus.unsubscribe(EventType.POSITION_OPENED, self._handle_event)
        self._bus.unsubscribe(EventType.POSITION_CLOSED, self._handle_event)
        logger.info("PortfolioManager shut down")

    # ─── Portfolio Update ──────────────────────────────────────────

    def update_portfolio(self) -> None:
        """
        Refresh account info, positions, and equity from MT5.

        Updates cached values, recalculates drawdown, checks
        margin health, and publishes portfolio events as needed.
        """
        if not self._mt5.is_connected():
            logger.debug("MT5 not connected — skipping portfolio update")
            return

        try:
            # Fetch account info
            account = self._mt5.get_account_info()
            if not account:
                logger.warning("Empty account info from MT5")
                return

            # Update cached values
            self._balance = account.get("balance", 0.0)
            self._equity = account.get("equity", 0.0)
            self._margin_used = account.get("margin", 0.0)
            self._free_margin = account.get("free_margin", 0.0)
            self._leverage = account.get("leverage", 1)
            self._currency = account.get("currency", "USD")

            # Initialize peak equity on first update
            if self._peak_equity == 0.0:
                self._peak_equity = self._equity
            if self._starting_balance == 0.0:
                self._starting_balance = self._balance

            # Track peak equity
            if self._equity > self._peak_equity:
                self._peak_equity = self._equity

            # Calculate and update drawdown
            drawdown = self.calculate_drawdown()
            self._state.update_drawdown(drawdown)

            # Calculate daily P&L
            daily_pnl = self.calculate_daily_pnl()
            self._state.update_daily_pnl(daily_pnl)

            # Update equity curve
            self._record_equity_point()

            # Check margin level
            margin_ok = self.check_margin_level()
            if not margin_ok:
                logger.warning(
                    "Margin level is unhealthy: used=%.2f free=%.2f",
                    self._margin_used, self._free_margin,
                )

            # Publish portfolio update
            self._bus.publish_simple(
                EventType.PORTFOLIO_UPDATE,
                data=self.get_portfolio_summary(),
                source="portfolio_manager",
            )

            self._last_update_time = time.time()
            logger.debug(
                "Portfolio updated: balance=%.2f equity=%.2f margin=%.2f "
                "free=%.2f dd=%.2f%%",
                self._balance, self._equity, self._margin_used,
                self._free_margin, drawdown,
            )

        except Exception as e:
            logger.error("Portfolio update error: %s", e)
            self._state.record_error("portfolio_manager", str(e))

    # ─── Portfolio Summary ──────────────────────────────────────────

    def get_portfolio_summary(self) -> Dict[str, Any]:
        """
        Get a comprehensive portfolio summary.

        Returns:
            Dict with: balance, equity, margin_used, free_margin,
            leverage, currency, daily_pnl, total_pnl, open_positions,
            drawdown_pct, margin_level_pct, drawdown_currency.
        """
        # Get position manager for counts
        try:
            pos_manager = get_position_manager()
            open_count = pos_manager.get_position_count()
        except Exception:
            open_count = self._state.open_position_count

        # Drawdown in currency
        drawdown_currency = self._peak_equity - self._equity if self._peak_equity > 0 else 0.0

        # Margin level percentage
        margin_level_pct = 0.0
        if self._margin_used > 0:
            margin_level_pct = (self._equity / self._margin_used) * 100.0

        return {
            "balance": round(self._balance, 2),
            "equity": round(self._equity, 2),
            "margin_used": round(self._margin_used, 2),
            "free_margin": round(self._free_margin, 2),
            "leverage": self._leverage,
            "currency": self._currency,
            "daily_pnl": round(self._daily_pnl, 2),
            "total_pnl": round(self._equity - self._starting_balance, 2),
            "open_positions_count": open_count,
            "drawdown_pct": round(self.calculate_drawdown(), 2),
            "drawdown_currency": round(drawdown_currency, 2),
            "peak_equity": round(self._peak_equity, 2),
            "margin_level_pct": round(margin_level_pct, 2),
            "margin_healthy": self.check_margin_level(),
            "last_update": self._last_update_time,
        }

    # ─── Drawdown Calculation ──────────────────────────────────────

    def calculate_drawdown(self) -> float:
        """
        Calculate current drawdown as a percentage from peak equity.

        Returns:
            Drawdown percentage (0.0 to 100.0+).
        """
        if self._peak_equity <= 0:
            return 0.0

        if self._equity >= self._peak_equity:
            return 0.0

        drawdown = ((self._peak_equity - self._equity) / self._peak_equity) * 100.0
        return round(drawdown, 2)

    # ─── Daily P&L ──────────────────────────────────────────────────

    def calculate_daily_pnl(self) -> float:
        """
        Calculate today's P&L based on equity change since the
        start of the trading day (or last balance reset).

        Uses the daily performance records from the DB if available,
        otherwise estimates from current equity vs starting balance.

        Returns:
            Today's P&L in account currency.
        """
        today = datetime.utcnow().strftime("%Y-%m-%d")

        # Reset daily tracking on new day
        if self._last_reset_date != today:
            try:
                # Try to get yesterday's closing balance from DB
                yesterday = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
                summary = self._db.get_performance_summary(days=1)
                # Use starting balance as reference
                self._last_reset_date = today
                self._starting_balance = self._balance if self._balance > 0 else self._starting_balance
            except Exception:
                self._last_reset_date = today

        # Daily PnL = current equity - starting balance (from today's open)
        self._daily_pnl = self._equity - self._starting_balance
        return round(self._daily_pnl, 2)

    # ─── Margin Check ──────────────────────────────────────────────

    def check_margin_level(self) -> bool:
        """
        Check if margin level is healthy.

        Returns:
            True if margin is healthy, False if dangerously low.
        """
        if self._margin_used <= 0:
            return True  # No margin used, always healthy

        margin_level = (self._equity / self._margin_used) * 100.0

        # Warning: below 200%
        if margin_level < 200.0:
            logger.warning(
                "Margin level low: %.1f%% (equity=%.2f margin=%.2f)",
                margin_level, self._equity, self._margin_used,
            )

        # Critical: below 100% — margin call territory
        if margin_level < 100.0:
            logger.critical(
                "CRITICAL: Margin level below 100%%: %.1f%% "
                "— risk of margin call!",
                margin_level,
            )
            self._state.set_risk_paused(True, reason="Margin level below 100%")
            return False

        # Danger: below 150%
        if margin_level < 150.0:
            logger.warning(
                "Margin level danger zone: %.1f%%", margin_level,
            )
            return False

        return True

    # ─── Equity Curve ──────────────────────────────────────────────

    def get_equity_curve(self, days: int = 30) -> List[Tuple[str, float]]:
        """
        Get the equity curve over the specified number of days.

        Returns equity from DB daily_performance records if available,
        falling back to in-memory tracking.

        Args:
            days: Number of days to look back.

        Returns:
            List of (date_string, equity) tuples, oldest first.
        """
        end_date = datetime.utcnow().strftime("%Y-%m-%d")
        start_date = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")

        try:
            daily_records = self._db.get_daily_performance(
                start_date=start_date,
                end_date=end_date,
            )

            if daily_records:
                curve: List[Tuple[str, float]] = []
                running_equity = self._starting_balance

                for record in daily_records:
                    # Equity = starting balance + cumulative PnL
                    running_equity += record.pnl
                    curve.append((record.date, round(running_equity, 2)))

                return curve
        except Exception as e:
            logger.debug("Failed to get equity curve from DB: %s", e)

        # Fallback to in-memory curve
        return [
            (datetime.fromtimestamp(ts).strftime("%Y-%m-%d"), round(eq, 2))
            for ts, eq in self._equity_curve
        ]

    def _record_equity_point(self) -> None:
        """Record current equity to the in-memory equity curve."""
        now = time.time()
        self._equity_curve.append((now, self._equity))

        # Keep only last 90 days worth of data (one point per 5 minutes)
        max_points = 90 * 24 * 12  # 90 days * 24 hours * 12 (5-min intervals)
        if len(self._equity_curve) > max_points:
            self._equity_curve = self._equity_curve[-max_points:]

    # ─── Event Handler ──────────────────────────────────────────────

    def _handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        POSITION_PNL_UPDATE: Refresh portfolio with new PnL data.
        POSITION_OPENED:     Update portfolio to reflect new position.
        POSITION_CLOSED:     Update portfolio after position closure.
        """
        try:
            if event.type in (
                EventType.POSITION_PNL_UPDATE,
                EventType.POSITION_OPENED,
                EventType.POSITION_CLOSED,
            ):
                # Debounce updates
                if self.needs_update():
                    self.update_portfolio()
                else:
                    # Light update: just recalc PnL
                    self.calculate_daily_pnl()

        except Exception as e:
            logger.error("PortfolioManager event handler error: %s", e)

    # ─── Utility ────────────────────────────────────────────────────

    def needs_update(self) -> bool:
        """Return True if enough time has elapsed since the last update."""
        return (time.time() - self._last_update_time) >= self._update_interval


# ─── Global singleton accessor ────────────────────────────────────

def get_portfolio_manager() -> PortfolioManager:
    return PortfolioManager()
