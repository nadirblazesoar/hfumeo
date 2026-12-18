# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Watchdog

Process watchdog that continuously monitors system health.
Runs as a BaseAgent inside the SystemManager so it participates
in the normal agent lifecycle.

Monitors:
- Agent health (via StateManager) -- restarts ERROR agents after 3 ticks
- MT5 connection -- reconnects with exponential backoff (max 3 retries)
- Memory usage -- RISK_WARNING if > 80%
- Disk space -- RISK_WARNING if < 500 MB free
- Publishes SYSTEM_HEARTBEAT every 30 seconds

Usage:
    watchdog = Watchdog(system_manager)
    system_manager.register(watchdog, start_priority=5)
"""

import logging
import shutil
import time
from typing import Dict, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventType, get_event_bus
from core.state_manager import (
    AgentState,
    ConnectionState,
    SystemPhase,
    get_state_manager,
)
from core.config import get_config

logger = logging.getLogger(__name__)


# ─── Watchdog thresholds ─────────────────────────────────────────
MEMORY_WARN_PCT: float = 80.0       # warn if memory usage exceeds this %
DISK_MIN_MB: int = 500              # warn if free disk below this many MB
ERROR_TICKS_BEFORE_RESTART: int = 3 # restart agent after N consecutive ERROR ticks
MT5_MAX_RETRIES: int = 3            # max MT5 reconnection attempts
MT5_BACKOFF_BASE: float = 5.0       # seconds -- exponential backoff base
HEARTBEAT_INTERVAL: float = 30.0    # seconds between SYSTEM_HEARTBEAT events


class Watchdog(BaseAgent):
    """
    System health watchdog agent.

    Subclass of BaseAgent with tick_interval=5.0 seconds.
    On each tick it checks:
      1. All registered agent states -- auto-restart stuck ERROR agents
      2. MT5 connection -- attempt reconnection if disconnected
      3. Memory & disk -- publish RISK_WARNING if thresholds exceeded
      4. Heartbeat -- publish SYSTEM_HEARTBEAT every 30 s

    The watchdog does NOT perform trading operations. It only
    observes and takes corrective action for infrastructure issues.
    """

    def __init__(self, system_manager=None):
        """
        Args:
            system_manager: Reference to the SystemManager for agent
                           restart capability. Stored as weak reference
                           to avoid circular imports.
        """
        super().__init__(name="watchdog", tick_interval=5.0)
        self._system_manager = system_manager

        # ٹریکنگ — tracking counters for each agent's consecutive ERROR ticks
        self._agent_error_ticks: Dict[str, int] = {}

        # MT5 reconnection state
        self._mt5_retry_count: int = 0
        self._mt5_last_retry: float = 0.0

        # Heartbeat timer
        self._last_heartbeat: float = time.time()

        self._logger = logging.getLogger("agent.watchdog")

    # ─── Lifecycle ────────────────────────────────────────────────

    def on_start(self) -> None:
        """Initialize watchdog state on startup."""
        self._agent_error_ticks.clear()
        self._mt5_retry_count = 0
        self._mt5_last_retry = 0.0
        self._last_heartbeat = time.time()
        self._logger.info("Watchdog started — monitoring system health")

    def on_stop(self) -> None:
        """Clean up watchdog state on shutdown."""
        self._agent_error_ticks.clear()
        self._logger.info("Watchdog stopped")

    def on_tick(self) -> None:
        """
        Main watchdog loop — called every 5 seconds by SystemManager.
        Runs all health checks in sequence.
        """
        try:
            self._check_agents()
            self._check_mt5()
            self._check_resources()
            self._check_heartbeat()
        except Exception as e:
            self._logger.error(f"Watchdog tick error: {e}")
            self._state_manager.record_error("watchdog", str(e))

    # ─── Agent Health Check ───────────────────────────────────────

    def _check_agents(self) -> None:
        """
        Check all agent states. If an agent is in ERROR state for
        more than ERROR_TICKS_BEFORE_RESTART consecutive ticks,
        attempt to restart it via SystemManager.
        """
        all_states = self._state_manager.get_all_agent_states()

        for agent_name, state_value in all_states.items():
            # خود واچ ڈاگ کو چھوڑ دیں — skip the watchdog itself
            if agent_name == self.name:
                continue

            if state_value == AgentState.ERROR.value:
                self._agent_error_ticks[agent_name] = (
                    self._agent_error_ticks.get(agent_name, 0) + 1
                )
                self._logger.debug(
                    f"Agent '{agent_name}' in ERROR state "
                    f"({self._agent_error_ticks[agent_name]}/{ERROR_TICKS_BEFORE_RESTART})"
                )

                if self._agent_error_ticks[agent_name] >= ERROR_TICKS_BEFORE_RESTART:
                    self._attempt_agent_restart(agent_name)
                    self._agent_error_ticks[agent_name] = 0  # reset counter
            else:
                # ایجنٹ ٹھیک ہے — agent is healthy, reset its error counter
                self._agent_error_ticks.pop(agent_name, None)

    def _attempt_agent_restart(self, agent_name: str) -> None:
        """
        Attempt to restart a stuck ERROR agent.

        Args:
            agent_name: Name of the agent to restart.
        """
        self._logger.warning(
            f"Agent '{agent_name}' in ERROR for {ERROR_TICKS_BEFORE_RESTART}+ ticks — "
            f"attempting restart"
        )

        if self._system_manager is None:
            self._logger.error("Cannot restart agent: no SystemManager reference")
            return

        agent = self._system_manager.get_agent(agent_name)
        if agent is None:
            self._logger.error(f"Cannot restart: agent '{agent_name}' not found in SystemManager")
            return

        try:
            # پہلے بند کریں، پھر دوبارہ شروع کریں — stop then start
            agent.stop()
            agent.start()
            self._logger.info(f"Agent '{agent_name}' restarted successfully")
        except Exception as e:
            self._logger.error(f"Failed to restart agent '{agent_name}': {e}")
            self._state_manager.record_error("watchdog", f"restart {agent_name}: {e}")

    # ─── MT5 Connection Check ─────────────────────────────────────

    def _check_mt5(self) -> None:
        """
        Monitor MT5 connection state. If disconnected, attempt
        reconnection with exponential backoff (max 3 retries).
        """
        mt5_state = self._state_manager.get_connection("mt5")

        if mt5_state in (ConnectionState.CONNECTED, ConnectionState.CONNECTING):
            # کنکشن ٹھیک ہے — connection healthy, reset retry counter
            self._mt5_retry_count = 0
            return

        if mt5_state == ConnectionState.RECONNECTING:
            return  # پہلے سے ری کنیکٹ ہو رہا ہے — already reconnecting

        # ٹائم آؤٹ چیک کریں — respect backoff timing
        now = time.time()
        backoff = MT5_BACKOFF_BASE * (2 ** self._mt5_retry_count)
        if now - self._mt5_last_retry < backoff:
            return

        if self._mt5_retry_count >= MT5_MAX_RETRIES:
            self._logger.error(
                f"MT5 reconnection failed after {MT5_MAX_RETRIES} retries — giving up"
            )
            self._state_manager.set_connection("mt5", ConnectionState.ERROR)
            self._event_bus.publish_simple(
                EventType.SYSTEM_ERROR,
                data={"component": "mt5", "message": "MT5 reconnection exhausted"},
                source="watchdog",
            )
            return

        # ری کنیکشن کی کوشش — attempt reconnection
        self._mt5_retry_count += 1
        self._mt5_last_retry = now
        self._logger.warning(
            f"MT5 disconnected ({mt5_state.value}) — retry {self._mt5_retry_count}/{MT5_MAX_RETRIES}"
        )
        self._state_manager.set_connection("mt5", ConnectionState.RECONNECTING)

        try:
            from trading.broker.mt5_connector import MT5Connector
            mt5 = MT5Connector()
            mt5.connect()
            new_state = mt5.get_state()
            self._state_manager.set_connection("mt5", new_state)
            if new_state == ConnectionState.CONNECTED:
                self._logger.info("MT5 reconnected successfully")
                self._mt5_retry_count = 0
        except Exception as e:
            self._logger.error(f"MT5 reconnection attempt failed: {e}")
            self._state_manager.record_error("watchdog", f"MT5 reconnect: {e}")
            if self._mt5_retry_count >= MT5_MAX_RETRIES:
                self._state_manager.set_connection("mt5", ConnectionState.ERROR)

    # ─── Resource Checks ──────────────────────────────────────────

    def _check_resources(self) -> None:
        """
        Check memory and disk usage. Publish RISK_WARNING events
        if thresholds are exceeded.
        """
        self._check_memory()
        self._check_disk()

    def _check_memory(self) -> None:
        """Warn if memory usage exceeds MEMORY_WARN_PCT percent."""
        try:
            import psutil
            mem = psutil.virtual_memory()
            usage_pct = mem.percent

            if usage_pct > MEMORY_WARN_PCT:
                self._logger.warning(
                    f"Memory usage high: {usage_pct:.1f}% "
                    f"(threshold: {MEMORY_WARN_PCT}%)"
                )
                self._event_bus.publish_simple(
                    EventType.RISK_WARNING,
                    data={
                        "type": "memory",
                        "usage_pct": round(usage_pct, 1),
                        "threshold_pct": MEMORY_WARN_PCT,
                        "total_mb": round(mem.total / (1024 * 1024), 1),
                        "available_mb": round(mem.available / (1024 * 1024), 1),
                        "message": f"Memory usage {usage_pct:.1f}% exceeds {MEMORY_WARN_PCT}% threshold",
                    },
                    source="watchdog",
                )
        except ImportError:
            # psutil نہیں ملا — memory check skipped gracefully
            pass
        except Exception as e:
            self._logger.debug(f"Memory check error: {e}")

    def _check_disk(self) -> None:
        """Warn if free disk space drops below DISK_MIN_MB megabytes."""
        try:
            from core.config import BASE_DIR
            disk_usage = shutil.disk_usage(str(BASE_DIR))
            free_mb = disk_usage.free / (1024 * 1024)

            if free_mb < DISK_MIN_MB:
                self._logger.warning(
                    f"Disk space low: {free_mb:.1f} MB free (threshold: {DISK_MIN_MB} MB)"
                )
                self._event_bus.publish_simple(
                    EventType.RISK_WARNING,
                    data={
                        "type": "disk",
                        "free_mb": round(free_mb, 1),
                        "threshold_mb": DISK_MIN_MB,
                        "total_gb": round(disk_usage.total / (1024 ** 3), 2),
                        "message": f"Disk space {free_mb:.1f} MB below {DISK_MIN_MB} MB threshold",
                    },
                    source="watchdog",
                )
        except Exception as e:
            self._logger.debug(f"Disk check error: {e}")

    # ─── Heartbeat ────────────────────────────────────────────────

    def _check_heartbeat(self) -> None:
        """
        Publish a SYSTEM_HEARTBEAT event every HEARTBEAT_INTERVAL seconds.
        Includes system-level diagnostics in the payload.
        """
        now = time.time()
        if now - self._last_heartbeat < HEARTBEAT_INTERVAL:
            return

        self._last_heartbeat = now

        # سسٹم کی مجموعی صورتحال — comprehensive system snapshot
        snapshot = self._state_manager.get_snapshot()
        snapshot["watchdog_ticks"] = self._tick_count
        snapshot["mt5_retry_count"] = self._mt5_retry_count
        snapshot["agents_in_error"] = list(self._agent_error_ticks.keys())

        self._event_bus.publish_simple(
            EventType.SYSTEM_HEARTBEAT,
            data=snapshot,
            source="watchdog",
        )
        self._logger.debug(
            f"Heartbeat sent — uptime: {snapshot.get('uptime_seconds', 0):.0f}s"
        )

    # ─── External control ─────────────────────────────────────────

    def start(self) -> None:
        """Start the watchdog (public API)."""
        super().start()

    def stop(self) -> None:
        """Stop the watchdog (public API)."""
        super().stop()

    def check(self) -> Dict:
        """
        Perform a one-shot health check and return results.
        Useful for external callers (dashboard, API) that want
        a synchronous health report without waiting for a tick.

        Returns:
            Dict with keys: agents, mt5, memory, disk, heartbeat_age
        """
        result = {
            "agents": self._state_manager.get_all_agent_states(),
            "connections": self._state_manager.get_all_connections(),
            "agents_in_error": dict(self._agent_error_ticks),
            "mt5_retry_count": self._mt5_retry_count,
        }

        # Memory
        try:
            import psutil
            mem = psutil.virtual_memory()
            result["memory_pct"] = round(mem.percent, 1)
            result["memory_available_mb"] = round(mem.available / (1024 * 1024), 1)
        except ImportError:
            result["memory_pct"] = None
            result["memory_available_mb"] = None

        # Disk
        try:
            from core.config import BASE_DIR
            disk = shutil.disk_usage(str(BASE_DIR))
            result["disk_free_mb"] = round(disk.free / (1024 * 1024), 1)
        except Exception:
            result["disk_free_mb"] = None

        # Heartbeat age
        result["heartbeat_age_s"] = round(time.time() - self._last_heartbeat, 1)

        return result
