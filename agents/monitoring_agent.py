# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Monitoring Agent

System health monitor. First agent to start (priority 0).
Tracks errors, heartbeats, connection states, and event bus health.
Publishes alerts when anomalies are detected.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.
"""

import time
from typing import Any, Dict, List, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import (
    SystemStateManager,
    AgentState,
    ConnectionState,
    get_state_manager,
)


class MonitoringAgent(BaseAgent):
    """
    System health monitor agent.

    Responsibilities:
    - Subscribe to SYSTEM_HEARTBEAT, SYSTEM_ERROR, AGENT_ERROR, RISK_WARNING
    - Periodic health check via on_tick(): log stats, check event bus, check connections
    - Track error counts and escalate when thresholds are exceeded
    - Provide get_health_report() for dashboard/API consumption

    This agent starts first (priority 0) so it can observe all subsequent
    agent startup and detect early failures.
    """

    def __init__(self):
        super().__init__(name="monitoring", tick_interval=2.0)

        # Error tracking
        self._error_count: int = 0
        self._error_history: List[Dict[str, Any]] = []
        self._max_error_history: int = 100
        self._recent_error_window: float = 60.0  # seconds
        self._recent_errors: List[Dict[str, Any]] = []

        # Warning escalation thresholds
        self._error_escalation_threshold: int = 10  # errors in window -> escalate
        self._last_escalation_time: float = 0.0
        self._escalation_cooldown: float = 120.0  # seconds between escalations

        # Health metrics
        self._tick_count: int = 0
        self._heartbeat_count: int = 0
        self._risk_warning_count: int = 0
        self._last_health_log: float = 0.0
        self._health_log_interval: float = 30.0  # log full report every 30s

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Subscribe to system events and log agent startup."""
        self._event_bus.subscribe_many(
            [EventType.SYSTEM_HEARTBEAT, EventType.SYSTEM_ERROR,
             EventType.AGENT_ERROR, EventType.RISK_WARNING],
            self.handle_event,
        )
        self._logger.info(
            "MonitoringAgent started — watching for heartbeats, errors, and warnings"
        )

    def on_stop(self) -> None:
        """Unsubscribe from all events and log final health."""
        self._event_bus.unsubscribe(EventType.SYSTEM_HEARTBEAT, self.handle_event)
        self._event_bus.unsubscribe(EventType.SYSTEM_ERROR, self.handle_event)
        self._event_bus.unsubscribe(EventType.AGENT_ERROR, self.handle_event)
        self._event_bus.unsubscribe(EventType.RISK_WARNING, self.handle_event)
        self._logger.info(
            "MonitoringAgent stopped — total errors tracked: %d", self._error_count
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic health check every 2 seconds.
        - Log system stats (agents, connections, uptime)
        - Check event bus health
        - Check connection states
        - Purge stale recent errors
        - Log full health report at interval
        """
        self._tick_count += 1
        now = time.time()

        # Purge stale recent errors
        self._purge_recent_errors(now)

        # Check connection states
        self._check_connections()

        # Log periodic full health report
        if now - self._last_health_log >= self._health_log_interval:
            self._last_health_log = now
            report = self.get_health_report()
            self._logger.info(
                "HEALTH | uptime=%.0fs errors=%d recent=%d agents=%d connections=%s",
                report["uptime_seconds"],
                report["total_errors"],
                report["recent_errors"],
                report["active_agents"],
                report["connection_summary"],
            )

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Route incoming events to appropriate handlers.
        - SYSTEM_ERROR / AGENT_ERROR -> log error, update error count, check escalation
        - RISK_WARNING -> log warning, check if should escalate
        - SYSTEM_HEARTBEAT -> log periodic status line
        """
        try:
            if event.type == EventType.SYSTEM_ERROR:
                self._on_system_error(event)

            elif event.type == EventType.AGENT_ERROR:
                self._on_agent_error(event)

            elif event.type == EventType.RISK_WARNING:
                self._on_risk_warning(event)

            elif event.type == EventType.SYSTEM_HEARTBEAT:
                self._on_heartbeat(event)

        except Exception as e:
            self._logger.error("MonitoringAgent event handler error: %s", e)

    # ─── Event Handlers ────────────────────────────────────────────

    def _on_system_error(self, event: Event) -> None:
        """Handle SYSTEM_ERROR: log, track, and potentially escalate."""
        data = event.data
        error_msg = data.get("error", str(data))
        source = event.source or "unknown"

        self._error_count += 1
        self._record_error(
            source=source,
            error=error_msg,
            level="error",
            event_type="SYSTEM_ERROR",
        )

        self._logger.error(
            "SYSTEM_ERROR from %s: %s", source, error_msg
        )

        # Also record in state manager
        self._state_manager.record_error(source, error_msg, level="error")

        # Check if escalation needed
        self._check_escalation()

    def _on_agent_error(self, event: Event) -> None:
        """Handle AGENT_ERROR: log, track, and potentially escalate."""
        data = event.data
        agent_name = data.get("agent", event.source or "unknown")
        error_msg = data.get("error", str(data))
        state = data.get("state", "")

        self._error_count += 1
        self._record_error(
            source=agent_name,
            error=error_msg,
            level="error",
            event_type="AGENT_ERROR",
        )

        self._logger.error(
            "AGENT_ERROR [%s] state=%s: %s", agent_name, state, error_msg
        )

        # Also record in state manager
        self._state_manager.record_error(agent_name, error_msg, level="error")

        # Check if escalation needed
        self._check_escalation()

    def _on_risk_warning(self, event: Event) -> None:
        """Handle RISK_WARNING: log warning, track count, check escalation."""
        data = event.data
        warning_type = data.get("type", "unknown")
        self._risk_warning_count += 1

        self._logger.warning(
            "RISK_WARNING [%s] #%d: %s",
            warning_type, self._risk_warning_count, data,
        )

        # Track as a lower-severity error for escalation purposes
        self._record_error(
            source=event.source or "risk",
            error=f"Risk warning: {warning_type}",
            level="warning",
            event_type="RISK_WARNING",
        )

    def _on_heartbeat(self, event: Event) -> None:
        """Handle SYSTEM_HEARTBEAT: acknowledge and log periodic status."""
        self._heartbeat_count += 1
        uptime = event.data.get("uptime", 0.0)
        self._logger.debug(
            "HEARTBEAT #%d | uptime=%.0fs errors=%d warnings=%d",
            self._heartbeat_count, uptime, self._error_count,
            self._risk_warning_count,
        )

    # ─── Health Checks ─────────────────────────────────────────────

    def _check_connections(self) -> None:
        """Check all connection states and log warnings for bad states."""
        connections = self._state_manager.get_all_connections()
        for name, state in connections.items():
            if state == ConnectionState.ERROR.value:
                self._logger.warning(
                    "Connection '%s' is in ERROR state", name
                )
            elif state == ConnectionState.RECONNECTING.value:
                self._logger.info(
                    "Connection '%s' is reconnecting...", name
                )

    def _check_escalation(self) -> None:
        """
        Check if error rate exceeds threshold and publish alert.
        Respects cooldown to avoid alert spam.
        """
        now = time.time()

        # Cooldown check
        if now - self._last_escalation_time < self._escalation_cooldown:
            return

        # Count recent errors
        recent_count = len(self._recent_errors)

        if recent_count >= self._error_escalation_threshold:
            self._last_escalation_time = now
            self._logger.critical(
                "ESCALATION: %d errors in last %.0f seconds — potential system issue",
                recent_count, self._recent_error_window,
            )
            self._event_bus.publish_simple(
                EventType.ALERT_NOTIFICATION,
                data={
                    "level": "critical",
                    "source": "monitoring",
                    "message": (
                        f"High error rate: {recent_count} errors in "
                        f"{self._recent_error_window:.0f}s"
                    ),
                    "recent_error_count": recent_count,
                    "total_errors": self._error_count,
                },
                source="monitoring_agent",
            )

    # ─── Error Tracking ────────────────────────────────────────────

    def _record_error(
        self,
        source: str,
        error: str,
        level: str = "error",
        event_type: str = "",
    ) -> None:
        """Record an error in the history and recent window."""
        entry = {
            "time": time.time(),
            "source": source,
            "error": error,
            "level": level,
            "event_type": event_type,
        }

        # Full history
        self._error_history.append(entry)
        if len(self._error_history) > self._max_error_history:
            self._error_history = self._error_history[-self._max_error_history:]

        # Recent window (for escalation check)
        self._recent_errors.append(entry)

    def _purge_recent_errors(self, now: float) -> None:
        """Remove errors older than the recent error window."""
        cutoff = now - self._recent_error_window
        self._recent_errors = [
            e for e in self._recent_errors if e["time"] >= cutoff
        ]

    # ─── Public API ────────────────────────────────────────────────

    def get_health_report(self) -> Dict[str, Any]:
        """
        Return a comprehensive health report dict.

        Returns:
            Dict with:
                - uptime_seconds: System uptime
                - total_errors: Cumulative error count
                - recent_errors: Errors in the last 60s
                - active_agents: Number of running agents
                - agent_states: Dict of agent_name -> state
                - connection_summary: Dict of connection_name -> state
                - event_bus_stats: Event bus statistics
                - heartbeat_count: Total heartbeats received
                - risk_warning_count: Total risk warnings
                - tick_count: Total ticks processed
        """
        agent_states = self._state_manager.get_all_agent_states()
        connections = self._state_manager.get_all_connections()
        event_bus_stats = self._event_bus.get_stats()

        # Count running agents
        active_agents = sum(
            1 for s in agent_states.values() if s == AgentState.RUNNING.value
        )

        return {
            "uptime_seconds": round(self._state_manager.uptime_seconds, 1),
            "total_errors": self._error_count,
            "recent_errors": len(self._recent_errors),
            "active_agents": active_agents,
            "total_agents": len(agent_states),
            "agent_states": agent_states,
            "connection_summary": connections,
            "event_bus_stats": event_bus_stats,
            "heartbeat_count": self._heartbeat_count,
            "risk_warning_count": self._risk_warning_count,
            "tick_count": self._tick_count,
            "system_phase": self._state_manager.phase.value,
        }
