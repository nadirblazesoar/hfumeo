# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Trading Agent

Trade execution coordinator. Coordinates the trading engine services
(signal_engine, execution_engine, position_manager, portfolio_manager)
but doesn't trade directly — it orchestrates them via events.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.

Key Flow:
    RISK_APPROVED event -> TradingAgent -> execution_engine.execute_signal()
    POSITION_OPENED event -> TradingAgent -> position_manager.sync_positions()
    POSITION_CLOSED event -> TradingAgent -> record in performance_tracker
    EXECUTION_FAILED event -> TradingAgent -> log error, potentially retry
"""

import logging
import time
from typing import Any, Dict, List, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class TradingAgent(BaseAgent):
    """
    Trade execution coordinator agent.

    Responsibilities:
    - Initialize and coordinate trading engine services
    - Handle RISK_APPROVED by passing to execution_engine.execute_signal()
    - Handle POSITION_OPENED by syncing with position_manager
    - Handle POSITION_CLOSED by recording performance
    - Handle EXECUTION_FAILED by logging and potentially retrying
    - Periodic tick: update PnL, sync positions, update portfolio

    This agent coordinates the trading engine services but doesn't
    trade directly. All execution goes through the ExecutionEngine.
    """

    def __init__(self):
        super().__init__(name="trading", tick_interval=1.0)

        # Engine service references (set in on_start)
        self._signal_engine: Optional[Any] = None
        self._execution_engine: Optional[Any] = None
        self._position_manager: Optional[Any] = None
        self._portfolio_manager: Optional[Any] = None

        # Performance tracking (today)
        self._today_pnl: float = 0.0
        self._today_trades: int = 0
        self._today_wins: int = 0
        self._today_losses: int = 0
        self._today_date: str = ""

        # Retry tracking for failed executions
        self._retry_queue: List[Dict[str, Any]] = []
        self._max_retry_queue_size: int = 20

        # Stats
        self._total_executions: int = 0
        self._total_failures: int = 0
        self._total_retries: int = 0

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Initialize trading engine services and subscribe to events."""
        # Subscribe to trading lifecycle events
        self._event_bus.subscribe_many(
            [
                EventType.RISK_APPROVED,
                EventType.POSITION_OPENED,
                EventType.POSITION_CLOSED,
                EventType.EXECUTION_FAILED,
            ],
            self.handle_event,
        )

        # Initialize engine services
        self._init_engines()

        # Reset daily tracking
        self._reset_daily_tracking()

        self._logger.info(
            "TradingAgent started — paper=%s live=%s",
            self._config.trading.paper_trading,
            self._config.trading.live_trading,
        )

    def on_stop(self) -> None:
        """Shutdown engines and unsubscribe from events."""
        for et in [
            EventType.RISK_APPROVED,
            EventType.POSITION_OPENED,
            EventType.POSITION_CLOSED,
            EventType.EXECUTION_FAILED,
        ]:
            self._event_bus.unsubscribe(et, self.handle_event)

        # Shutdown engine services
        if self._signal_engine:
            try:
                self._signal_engine.shutdown()
            except Exception:
                pass
        if self._execution_engine:
            try:
                self._execution_engine.shutdown()
            except Exception:
                pass
        if self._position_manager:
            try:
                self._position_manager.shutdown()
            except Exception:
                pass
        if self._portfolio_manager:
            try:
                self._portfolio_manager.shutdown()
            except Exception:
                pass

        self._logger.info(
            "TradingAgent stopped — executions=%d failures=%d retries=%d",
            self._total_executions, self._total_failures, self._total_retries,
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic tick every 1 second.
        - Update PnL across all positions
        - Sync positions with MT5 if needed
        - Update portfolio
        - Process retry queue
        - Reset daily counters on new day
        """
        # Check for new day
        self._check_new_day()

        # Update PnL for open positions
        if self._position_manager:
            try:
                pnl_result = self._position_manager.update_pnl()
                self._today_pnl = pnl_result.get("total_pnl", 0.0)
            except Exception as e:
                self._logger.debug("PnL update error: %s", e)

        # Sync positions periodically
        if self._position_manager and self._position_manager.needs_sync():
            try:
                count = self._position_manager.sync_positions()
                if count > 0:
                    self._logger.debug("Position sync: %d open positions", count)
            except Exception as e:
                self._logger.debug("Position sync error: %s", e)

        # Update portfolio
        if self._portfolio_manager and self._portfolio_manager.needs_update():
            try:
                self._portfolio_manager.update_portfolio()
            except Exception as e:
                self._logger.debug("Portfolio update error: %s", e)

        # Process retry queue
        self._process_retry_queue()

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Route trading lifecycle events:
        - RISK_APPROVED -> pass to execution_engine.execute_signal()
        - POSITION_OPENED -> sync with position_manager
        - POSITION_CLOSED -> record in performance_tracker
        - EXECUTION_FAILED -> log error, add to retry queue
        """
        try:
            if event.type == EventType.RISK_APPROVED:
                self._on_risk_approved(event)

            elif event.type == EventType.POSITION_OPENED:
                self._on_position_opened(event)

            elif event.type == EventType.POSITION_CLOSED:
                self._on_position_closed(event)

            elif event.type == EventType.EXECUTION_FAILED:
                self._on_execution_failed(event)

        except Exception as e:
            self._logger.error("TradingAgent event handler error: %s", e)
            self._state_manager.record_error("trading_agent", str(e))

    # ─── Event Handlers ────────────────────────────────────────────

    def _on_risk_approved(self, event: Event) -> None:
        """
        Handle RISK_APPROVED: pass signal to execution_engine.

        The risk engine has approved this signal with position sizing.
        Forward to the execution engine for order placement.
        """
        signal_data = event.data
        signal_uid = signal_data.get("signal_uid", "")
        symbol = signal_data.get("symbol", "")
        direction = signal_data.get("direction", "")

        self._logger.info(
            "RISK_APPROVED received for %s — forwarding to execution engine",
            signal_uid,
        )

        if self._execution_engine is None:
            self._logger.error(
                "Execution engine not initialized — cannot execute %s",
                signal_uid,
            )
            return

        try:
            result = self._execution_engine.execute_signal(signal_data)
            self._total_executions += 1

            if result.get("success", False):
                self._today_trades += 1
                self._logger.info(
                    "Execution result: ticket=%d %s %s vol=%.2f",
                    result.get("ticket", 0),
                    direction, symbol,
                    result.get("volume", 0.0),
                )
            else:
                self._total_failures += 1
                self._logger.warning(
                    "Execution failed for %s: %s",
                    signal_uid, result.get("error", "unknown"),
                )
        except Exception as e:
            self._total_failures += 1
            self._logger.error(
                "Execution exception for %s: %s", signal_uid, e
            )
            self._state_manager.record_error(
                "trading_agent", f"Execution error: {e}"
            )

    def _on_position_opened(self, event: Event) -> None:
        """
        Handle POSITION_OPENED: sync with position_manager.

        When a new position is confirmed, ensure the position_manager
        has it tracked in its internal cache.
        """
        data = event.data
        ticket = data.get("ticket", 0)
        symbol = data.get("symbol", "")
        strategy = data.get("strategy", "")

        self._logger.info(
            "Position opened: ticket=%d %s [%s]", ticket, symbol, strategy
        )

        # Position manager subscribes to this event directly,
        # but we trigger an explicit sync to ensure consistency
        if self._position_manager:
            try:
                import threading
                # Sync in a thread to avoid blocking the event handler
                t = threading.Thread(
                    target=self._position_manager.sync_positions,
                    daemon=True,
                )
                t.start()
            except Exception as e:
                self._logger.debug(
                    "Background position sync failed: %s", e
                )

    def _on_position_closed(self, event: Event) -> None:
        """
        Handle POSITION_CLOSED: record trade in performance tracking.

        Updates daily win/loss counters and syncs positions.
        """
        data = event.data
        ticket = data.get("ticket", 0)
        reason = data.get("reason", "")

        self._logger.info(
            "Position closed: ticket=%d reason=%s", ticket, reason
        )

        # Track win/loss based on reason
        if "tp" in reason.lower() or "profit" in reason.lower():
            self._today_wins += 1
        elif "sl" in reason.lower() or "stop" in reason.lower():
            self._today_losses += 1

        # Sync positions after close
        if self._position_manager:
            try:
                self._position_manager.sync_positions()
            except Exception as e:
                self._logger.debug("Post-close sync error: %s", e)

        # Update portfolio after close
        if self._portfolio_manager:
            try:
                self._portfolio_manager.update_portfolio()
            except Exception as e:
                self._logger.debug("Post-close portfolio update error: %s", e)

    def _on_execution_failed(self, event: Event) -> None:
        """
        Handle EXECUTION_FAILED: log error and add to retry queue.

        Retries are limited by config and only for transient errors.
        """
        data = event.data
        signal_uid = data.get("signal_uid", "")
        symbol = data.get("symbol", "")
        error = data.get("error", "unknown")
        attempts = data.get("attempts", 1)

        self._logger.error(
            "EXECUTION_FAILED: %s %s uid=%s error='%s' attempts=%d",
            symbol, data.get("direction", ""), signal_uid, error, attempts,
        )

        # Add to retry queue if within retry limit
        max_attempts = self._config.trading.retry_attempts
        if attempts < max_attempts and len(self._retry_queue) < self._max_retry_queue_size:
            retry_entry = {
                "signal_data": data,
                "next_retry_time": time.time() + self._config.trading.retry_delay_sec,
                "attempts": attempts,
            }
            self._retry_queue.append(retry_entry)
            self._logger.info(
                "Added to retry queue: %s (queue_size=%d)",
                signal_uid, len(self._retry_queue),
            )

    # ─── Retry Queue ───────────────────────────────────────────────

    def _process_retry_queue(self) -> None:
        """Process pending retries whose time has come."""
        now = time.time()
        remaining = []

        for entry in self._retry_queue:
            if now >= entry["next_retry_time"]:
                signal_data = entry["signal_data"]
                signal_uid = signal_data.get("signal_uid", "")

                self._logger.info(
                    "Retrying execution for %s (attempt %d)",
                    signal_uid, entry["attempts"] + 1,
                )

                if self._execution_engine:
                    try:
                        result = self._execution_engine.execute_signal(signal_data)
                        self._total_retries += 1

                        if result.get("success", False):
                            self._today_trades += 1
                            self._logger.info(
                                "Retry succeeded: %s ticket=%d",
                                signal_uid, result.get("ticket", 0),
                            )
                        else:
                            self._logger.warning(
                                "Retry failed: %s — %s",
                                signal_uid, result.get("error", "unknown"),
                            )
                    except Exception as e:
                        self._logger.error(
                            "Retry exception for %s: %s", signal_uid, e
                        )
                # Don't re-add — either it succeeded or permanently failed
            else:
                remaining.append(entry)

        self._retry_queue = remaining

    # ─── Engine Initialization ──────────────────────────────────────

    def _init_engines(self) -> None:
        """Initialize all trading engine service singletons."""
        try:
            from trading.engine.signal_engine import get_signal_engine
            self._signal_engine = get_signal_engine()
            self._signal_engine.initialize()
            self._logger.info("SignalEngine initialized")
        except Exception as e:
            self._logger.error("Failed to init SignalEngine: %s", e)

        try:
            from trading.engine.execution_engine import get_execution_engine
            self._execution_engine = get_execution_engine()
            self._execution_engine.initialize()
            self._logger.info("ExecutionEngine initialized")
        except Exception as e:
            self._logger.error("Failed to init ExecutionEngine: %s", e)

        try:
            from trading.engine.position_manager import get_position_manager
            self._position_manager = get_position_manager()
            self._position_manager.initialize()
            self._logger.info("PositionManager initialized")
        except Exception as e:
            self._logger.error("Failed to init PositionManager: %s", e)

        try:
            from trading.engine.portfolio_manager import get_portfolio_manager
            self._portfolio_manager = get_portfolio_manager()
            self._portfolio_manager.initialize()
            self._logger.info("PortfolioManager initialized")
        except Exception as e:
            self._logger.error("Failed to init PortfolioManager: %s", e)

    # ─── Daily Tracking ─────────────────────────────────────────────

    def _check_new_day(self) -> None:
        """Reset daily counters at the start of a new trading day."""
        from datetime import datetime
        today = datetime.utcnow().strftime("%Y-%m-%d")
        if today != self._today_date:
            self._logger.info(
                "New trading day: %s (was %s) — resetting counters. "
                "Yesterday: pnl=%.2f trades=%d wins=%d losses=%d",
                today, self._today_date,
                self._today_pnl, self._today_trades,
                self._today_wins, self._today_losses,
            )
            self._reset_daily_tracking()

    def _reset_daily_tracking(self) -> None:
        """Reset all daily performance counters."""
        from datetime import datetime
        self._today_pnl = 0.0
        self._today_trades = 0
        self._today_wins = 0
        self._today_losses = 0
        self._today_date = datetime.utcnow().strftime("%Y-%m-%d")

    # ─── Public API ────────────────────────────────────────────────

    def get_trading_status(self) -> Dict[str, Any]:
        """
        Return a comprehensive trading status dict.

        Returns:
            Dict with:
                - open_positions: count and details
                - today_pnl, today_trades, today_wins, today_losses
                - total_executions, total_failures, total_retries
                - retry_queue_size
                - portfolio_summary (if available)
                - position_summary (if available)
        """
        # Get position summary
        position_summary = {}
        if self._position_manager:
            try:
                position_summary = self._position_manager.get_summary()
            except Exception:
                pass

        # Get portfolio summary
        portfolio_summary = {}
        if self._portfolio_manager:
            try:
                portfolio_summary = self._portfolio_manager.get_portfolio_summary()
            except Exception:
                pass

        return {
            "open_positions": self._state_manager.open_position_count,
            "today_pnl": round(self._today_pnl, 2),
            "today_trades": self._today_trades,
            "today_wins": self._today_wins,
            "today_losses": self._today_losses,
            "total_executions": self._total_executions,
            "total_failures": self._total_failures,
            "total_retries": self._total_retries,
            "retry_queue_size": len(self._retry_queue),
            "position_summary": position_summary,
            "portfolio_summary": portfolio_summary,
            "trading_mode": (
                "live" if self._config.trading.live_trading
                else "paper" if self._config.trading.paper_trading
                else "unknown"
            ),
        }
