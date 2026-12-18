# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Risk Agent

Risk management coordinator. The gatekeeper between signal generation
and trade execution. Receives SIGNAL_GENERATED events from the
StrategyManagerAgent, runs them through the RiskEngine, and publishes
RISK_APPROVED or RISK_REJECTED.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.

Key Flow:
    SIGNAL_GENERATED event -> RiskAgent -> risk_engine.check_signal()
    If approved -> publishes RISK_APPROVED (TradingAgent picks it up)
    If rejected -> publishes RISK_REJECTED
    RISK_LIMIT_BREACHED -> emergency_stop() pauses all trading
"""

import logging
import time
from typing import Any, Dict, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class RiskAgent(BaseAgent):
    """
    Risk management coordinator agent.

    Responsibilities:
    - Initialize risk_engine, drawdown_guard, daily_loss_guard, correlation_checker
    - On SIGNAL_GENERATED: pass to risk_engine.check_signal() (the KEY flow)
    - On RISK_LIMIT_BREACHED: pause all trading, log critical alert
    - On PORTFOLIO_UPDATE: update drawdown guard
    - On POSITION_OPENED: update correlation checker
    - Periodic tick: update drawdown with current equity, check daily PnL
    - Provide emergency_stop() for immediate trading halt
    - Provide get_risk_status() for dashboard/API

    This agent is the single point of risk control between strategies
    and execution. No trade executes without passing through here.
    """

    def __init__(self):
        super().__init__(name="risk", tick_interval=3.0)

        # Risk service references (set in on_start)
        self._risk_engine: Optional[Any] = None
        self._drawdown_guard: Optional[Any] = None
        self._daily_loss_guard: Optional[Any] = None
        self._correlation_checker: Optional[Any] = None

        # Local tracking
        self._signals_checked: int = 0
        self._signals_approved: int = 0
        self._signals_rejected: int = 0
        self._emergency_stops: int = 0
        self._is_emergency_stopped: bool = False
        self._emergency_reason: str = ""

        # Tick counter for periodic summary publishing
        self._tick_count: int = 0
        self._summary_interval: int = 20  # publish summary every 20 ticks (~60s)

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Initialize risk engine and sub-guards, subscribe to events."""
        self._init_risk_services()

        self._event_bus.subscribe_many(
            [
                EventType.SIGNAL_GENERATED,
                EventType.RISK_LIMIT_BREACHED,
                EventType.PORTFOLIO_UPDATE,
                EventType.POSITION_OPENED,
            ],
            self.handle_event,
        )

        self._logger.info(
            "RiskAgent started — max_risk=%.1f%% max_dd=%.1f%% max_daily_loss=%.1f%%",
            self._config.risk.max_risk_per_trade_pct,
            self._config.risk.max_drawdown_pct,
            self._config.risk.max_daily_loss_pct,
        )

    def on_stop(self) -> None:
        """Shutdown risk services and unsubscribe from events."""
        for et in [
            EventType.SIGNAL_GENERATED,
            EventType.RISK_LIMIT_BREACHED,
            EventType.PORTFOLIO_UPDATE,
            EventType.POSITION_OPENED,
        ]:
            self._event_bus.unsubscribe(et, self.handle_event)

        if self._risk_engine:
            try:
                self._risk_engine.shutdown()
            except Exception:
                pass

        self._logger.info(
            "RiskAgent stopped — checked=%d approved=%d rejected=%d emergencies=%d",
            self._signals_checked, self._signals_approved,
            self._signals_rejected, self._emergency_stops,
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic tick every 3 seconds.
        - Update drawdown guard with current equity
        - Check daily PnL
        - Publish periodic risk summary for dashboard
        """
        self._tick_count += 1

        self._update_drawdown()
        self._check_daily_pnl()

        if self._tick_count % self._summary_interval == 0:
            self._publish_risk_summary()

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Route risk events:
        - SIGNAL_GENERATED -> pass to risk_engine.check_signal()
        - RISK_LIMIT_BREACHED -> pause all trading
        - PORTFOLIO_UPDATE -> update drawdown guard
        - POSITION_OPENED -> update correlation checker
        """
        try:
            if event.type == EventType.SIGNAL_GENERATED:
                self._on_signal_generated(event)

            elif event.type == EventType.RISK_LIMIT_BREACHED:
                self._on_risk_limit_breached(event)

            elif event.type == EventType.PORTFOLIO_UPDATE:
                self._on_portfolio_update(event)

            elif event.type == EventType.POSITION_OPENED:
                self._on_position_opened(event)

        except Exception as e:
            self._logger.error("RiskAgent event handler error: %s", e)
            self._state_manager.record_error("risk_agent", str(e))

    # ─── Event Handlers ────────────────────────────────────────────

    def _on_signal_generated(self, event: Event) -> None:
        """
        Handle SIGNAL_GENERATED — THE KEY FLOW.

        Receives a signal from the StrategyManagerAgent, passes it
        through the risk_engine for all risk checks, and publishes
        RISK_APPROVED or RISK_REJECTED.

        This is the single point where signals become approved for execution.
        No direct call to TradingAgent — it listens for RISK_APPROVED.
        """
        signal_data = event.data
        signal_uid = signal_data.get("uid", signal_data.get("signal_uid", ""))
        symbol = signal_data.get("symbol", "?")
        direction = signal_data.get("direction", "?")
        strategy = signal_data.get("strategy", "?")

        self._signals_checked += 1

        self._logger.info(
            "─── SIGNAL_RECEIVED: %s %s [%s] uid=%s ───",
            direction, symbol, strategy, signal_uid,
        )

        # Check if trading is paused (emergency or risk limit)
        if self._state_manager.risk_paused:
            self._signals_rejected += 1
            self._logger.warning(
                "Signal REJECTED: trading is paused (emergency) — %s %s",
                direction, symbol,
            )
            self._event_bus.publish_simple(
                EventType.RISK_REJECTED,
                data={
                    **signal_data,
                    "reason": "Trading is paused (emergency/risk limit)",
                    "check": "emergency_pause",
                },
                source="risk_agent",
            )
            return

        if self._risk_engine is None:
            self._signals_rejected += 1
            self._logger.error("Signal REJECTED: risk engine not initialized")
            return

        # Run all risk checks via the risk engine
        approved, reason = self._risk_engine.check_signal(signal_data)

        if approved:
            # Calculate position size
            volume = self._risk_engine.calculate_position_size(signal_data)

            # Enrich signal data with volume and publish RISK_APPROVED
            approved_data = {
                **signal_data,
                "volume": volume,
                "risk_checks_passed": True,
            }

            self._signals_approved += 1

            self._event_bus.publish_simple(
                EventType.RISK_APPROVED,
                data=approved_data,
                source="risk_agent",
            )

            self._logger.info(
                "SIGNAL APPROVED: %s %s [%s] vol=%.2f uid=%s",
                direction, symbol, strategy, volume, signal_uid,
            )
        else:
            self._signals_rejected += 1

            self._event_bus.publish_simple(
                EventType.RISK_REJECTED,
                data={
                    **signal_data,
                    "reason": reason,
                    "risk_checks_passed": False,
                },
                source="risk_agent",
            )

            self._logger.warning(
                "SIGNAL REJECTED: %s %s [%s] — %s",
                direction, symbol, strategy, reason,
            )

    def _on_risk_limit_breached(self, event: Event) -> None:
        """
        Handle RISK_LIMIT_BREACHED: immediately pause all trading.

        This is a critical event from the drawdown guard or daily loss guard.
        Triggers emergency_stop() to halt all new trades.
        """
        data = event.data
        breach_type = data.get("type", "unknown")
        reason = data.get("reason", data.get("type", "Risk limit breached"))

        self._logger.critical(
            "RISK LIMIT BREACHED [%s]: %s — initiating emergency stop",
            breach_type, reason,
        )

        self.emergency_stop(reason)

    def _on_portfolio_update(self, event: Event) -> None:
        """Handle PORTFOLIO_UPDATE: update drawdown guard with new equity."""
        equity = event.data.get("equity", 0.0)
        if equity and equity > 0 and self._drawdown_guard:
            try:
                self._drawdown_guard.update(equity)
            except Exception as e:
                self._logger.debug("Drawdown guard update error: %s", e)

    def _on_position_opened(self, event: Event) -> None:
        """
        Handle POSITION_OPENED: update correlation checker.
        The correlation checker also subscribes directly, but this
        ensures it is processed through the risk agent's oversight.
        """
        symbol = event.data.get("symbol", "")
        if symbol and self._correlation_checker:
            try:
                allowed, correlated = self._correlation_checker.check_new_position(symbol)
                if not allowed:
                    self._logger.warning(
                        "Correlation warning: %s opened with correlated positions: %s",
                        symbol, correlated,
                    )
            except Exception as e:
                self._logger.debug("Correlation check error: %s", e)

    # ─── Risk Service Initialization ───────────────────────────────

    def _init_risk_services(self) -> None:
        """Initialize all risk management service singletons."""
        try:
            from trading.risk.drawdown_guard import get_drawdown_guard
            self._drawdown_guard = get_drawdown_guard()
            self._drawdown_guard.initialize()
            self._logger.info("DrawdownGuard initialized")
        except Exception as e:
            self._logger.error("Failed to init DrawdownGuard: %s", e)

        try:
            from trading.risk.daily_loss_guard import get_daily_loss_guard
            self._daily_loss_guard = get_daily_loss_guard()
            self._daily_loss_guard.initialize()
            self._logger.info("DailyLossGuard initialized")
        except Exception as e:
            self._logger.error("Failed to init DailyLossGuard: %s", e)

        try:
            from trading.risk.correlation_checker import get_correlation_checker
            self._correlation_checker = get_correlation_checker()
            self._correlation_checker.initialize()
            self._logger.info("CorrelationChecker initialized")
        except Exception as e:
            self._logger.error("Failed to init CorrelationChecker: %s", e)

        try:
            from trading.risk.risk_engine import get_risk_engine
            self._risk_engine = get_risk_engine()
            self._risk_engine.initialize()
            self._logger.info("RiskEngine initialized")
        except Exception as e:
            self._logger.error("Failed to init RiskEngine: %s", e)

    # ─── Periodic Risk Updates ─────────────────────────────────────

    def _update_drawdown(self) -> None:
        """Update drawdown guard with current equity from portfolio state."""
        if self._drawdown_guard is None:
            return

        try:
            from trading.engine.portfolio_manager import get_portfolio_manager
            portfolio = get_portfolio_manager()
            equity = getattr(portfolio, "_equity", 0.0)

            if equity and equity > 0:
                self._drawdown_guard.update(equity)
        except Exception as e:
            self._logger.debug("Drawdown update error: %s", e)

    def _check_daily_pnl(self) -> None:
        """Check daily P&L and update the daily loss guard."""
        if self._daily_loss_guard is None:
            return

        try:
            daily_pnl = self._state_manager.daily_pnl
            from trading.engine.portfolio_manager import get_portfolio_manager
            portfolio = get_portfolio_manager()
            equity = getattr(portfolio, "_equity", 0.0)

            if equity and equity > 0:
                self._daily_loss_guard.update(daily_pnl, equity)
        except Exception as e:
            self._logger.debug("Daily PnL check error: %s", e)

    def _publish_risk_summary(self) -> None:
        """Publish a risk summary event for dashboard consumption."""
        try:
            summary = self.get_risk_status()
            self._event_bus.publish_simple(
                EventType.DASHBOARD_UPDATE,
                data={"risk": summary},
                source="risk_agent",
            )
        except Exception as e:
            self._logger.debug("Risk summary publish error: %s", e)

    # ─── Emergency Stop ────────────────────────────────────────────

    def emergency_stop(self, reason: str = "") -> None:
        """
        Immediately pause all trading.

        Sets risk_paused in state manager, pauses the risk engine,
        and publishes RISK_LIMIT_BREACHED for any listening agents.

        Args:
            reason: Human-readable reason for the emergency stop.
        """
        self._is_emergency_stopped = True
        self._emergency_reason = reason
        self._emergency_stops += 1

        self._logger.critical(
            "EMERGENCY STOP #%d: %s", self._emergency_stops, reason,
        )

        # Pause via state manager
        self._state_manager.set_risk_paused(True, reason=reason)

        # Pause the risk engine directly
        if self._risk_engine:
            try:
                self._risk_engine.pause_risk(reason)
            except Exception as e:
                self._logger.error("Failed to pause risk engine: %s", e)

        # Publish breach event for other agents
        self._event_bus.publish_simple(
            EventType.RISK_LIMIT_BREACHED,
            data={
                "type": "emergency_stop",
                "reason": reason,
                "emergency_count": self._emergency_stops,
            },
            source="risk_agent",
        )

    # ─── Public API ────────────────────────────────────────────────

    def get_risk_status(self) -> Dict[str, Any]:
        """
        Return a comprehensive risk status dict.

        Returns:
            Dict with:
                - signals_checked, signals_approved, signals_rejected
                - is_paused, is_emergency_stopped, emergency_reason
                - drawdown: drawdown guard status
                - daily_loss: daily loss guard status
                - correlation: correlation checker status
                - risk_engine_stats: risk engine statistics
        """
        # Gather sub-guard statuses
        drawdown_status = {}
        if self._drawdown_guard:
            try:
                drawdown_status = self._drawdown_guard.get_status()
            except Exception:
                pass

        daily_loss_status = {}
        if self._daily_loss_guard:
            try:
                daily_loss_status = self._daily_loss_guard.get_status()
            except Exception:
                pass

        correlation_status = {}
        if self._correlation_checker:
            try:
                correlation_status = self._correlation_checker.get_status()
            except Exception:
                pass

        # Risk engine stats
        risk_engine_stats = {}
        if self._risk_engine:
            try:
                risk_engine_stats = self._risk_engine.get_stats()
            except Exception:
                pass

        return {
            "signals_checked": self._signals_checked,
            "signals_approved": self._signals_approved,
            "signals_rejected": self._signals_rejected,
            "approval_rate": (
                round(self._signals_approved / self._signals_checked * 100, 1)
                if self._signals_checked > 0 else 0.0
            ),
            "is_paused": self._state_manager.risk_paused,
            "is_emergency_stopped": self._is_emergency_stopped,
            "emergency_reason": self._emergency_reason,
            "emergency_count": self._emergency_stops,
            "drawdown": drawdown_status,
            "daily_loss": daily_loss_status,
            "correlation": correlation_status,
            "risk_engine_stats": risk_engine_stats,
        }
