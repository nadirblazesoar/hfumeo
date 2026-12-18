# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - System Manager

Central orchestrator that manages the lifecycle of all agents and
core services. Agents never communicate directly; all coordination
happens through the EventBus and StateManager.
"""

import asyncio
import logging
import signal as sig
import sys
import time
import traceback
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Set

from .config import ConfigManager, get_config
from .event_bus import EventBus, EventType, Event, get_event_bus
from .state_manager import (
    SystemStateManager, SystemPhase, AgentState,
    ConnectionState, get_state_manager,
)

logger = logging.getLogger(__name__)


# ─── Base Agent Interface ─────────────────────────────────────────

class BaseAgent(ABC):
    """
    Abstract base class for all NEXUS agents.
    
    Every agent must:
    1. Call super().__init__(name) in __init__
    2. Implement on_start() for initialization logic
    3. Implement on_stop() for cleanup logic
    4. Implement the main loop in on_tick() (called periodically)
    5. Use event_bus.publish() to communicate, never direct imports
    
    Lifecycle:
        SystemManager.start_all() calls on_start() for each agent
        SystemManager._agent_loop() calls on_tick() in a loop
        SystemManager.stop_all() calls on_stop() for each agent
    """

    def __init__(self, name: str, tick_interval: float = 1.0):
        self.name = name
        self.tick_interval = tick_interval
        self._event_bus: EventBus = get_event_bus()
        self._state_manager: SystemStateManager = get_state_manager()
        self._config: ConfigManager = get_config()
        self._running: bool = False
        self._logger = logging.getLogger(f"agent.{name}")
        self._tick_count: int = 0

    @abstractmethod
    def on_start(self) -> None:
        """Called once when the agent is started. Initialize resources here."""
        ...

    @abstractmethod
    def on_stop(self) -> None:
        """Called once when the agent is stopped. Clean up resources here."""
        ...

    def on_tick(self) -> None:
        """
        Called periodically (every tick_interval seconds).
        Override this for agents that need a periodic polling loop.
        Default implementation does nothing (event-driven agents).
        """
        pass

    def handle_event(self, event: Event) -> None:
        """
        Called when a subscribed event is received.
        Override this to react to specific events.
        Default: logs at DEBUG level.
        """
        self._logger.debug(f"Received: {event.type.value} from {event.source}")

    def start(self) -> None:
        """Start the agent (called by SystemManager)."""
        try:
            self._state_manager.set_agent_state(self.name, AgentState.STARTING)
            self.on_start()
            self._running = True
            self._state_manager.set_agent_state(self.name, AgentState.RUNNING)
            self._logger.info(f"Agent started (tick_interval={self.tick_interval}s)")
        except Exception as e:
            self._running = False
            self._state_manager.set_agent_state(self.name, AgentState.ERROR)
            self._state_manager.record_error(self.name, str(e))
            self._logger.error(f"Agent start failed: {e}\n{traceback.format_exc()}")
            raise

    def stop(self) -> None:
        """Stop the agent (called by SystemManager)."""
        try:
            self._running = False
            self.on_stop()
            self._state_manager.set_agent_state(self.name, AgentState.STOPPED)
            self._logger.info("Agent stopped")
        except Exception as e:
            self._state_manager.record_error(self.name, str(e))
            self._logger.error(f"Agent stop error: {e}")

    def is_running(self) -> bool:
        return self._running


class SystemManager:
    """
    Central system orchestrator for NEXUS AUTO SYSTEM.
    
    Responsibilities:
    - Register and manage all agents
    - Control agent lifecycle (start/stop/pause)
    - Run the main event loop with periodic agent ticks
    - Handle graceful shutdown (Ctrl+C, signals)
    - Coordinate startup sequence (DB -> MT5 -> Browser -> Agents)
    
    Usage:
        manager = SystemManager()
        manager.register(my_agent)
        manager.start_all()
        # ... system runs ...
        manager.stop_all()
    """

    def __init__(self):
        self._agents: Dict[str, BaseAgent] = {}
        self._start_order: List[str] = []
        self._event_bus: EventBus = get_event_bus()
        self._state: SystemStateManager = get_state_manager()
        self._config: ConfigManager = get_config()
        self._logger = logging.getLogger("system_manager")
        self._running: bool = False
        self._shutdown_requested: bool = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        # Register signal handlers for graceful shutdown
        sig.signal(sig.SIGINT, self._signal_handler)
        sig.signal(sig.SIGTERM, self._signal_handler)

    # ─── Agent Registration ───────────────────────────────────────

    def register(self, agent: BaseAgent, start_priority: int = 100) -> None:
        """
        Register an agent with the system.
        
        Args:
            agent: The agent instance to register
            start_priority: Lower number = starts first (0=first, 100=default, 200+=last)
        """
        if agent.name in self._agents:
            self._logger.warning(f"Agent '{agent.name}' already registered, replacing")
        self._agents[agent.name] = agent

        # Insert in priority order
        inserted = False
        for i, name in enumerate(self._start_order):
            if start_priority < self._agents[name].tick_interval:  # simple ordering
                self._start_order.insert(i, agent.name)
                inserted = True
                break
        if not inserted:
            self._start_order.append(agent.name)

        self._logger.info(f"Registered agent: {agent.name} (priority={start_priority})")

    def unregister(self, agent_name: str) -> None:
        """Remove an agent from the system."""
        if agent_name in self._agents:
            del self._agents[agent_name]
            self._start_order.remove(agent_name)
            self._logger.info(f"Unregistered agent: {agent_name}")

    # ─── Startup Sequence ─────────────────────────────────────────

    def start_all(self) -> None:
        """
        Start the entire NEXUS system.
        
        Startup order:
        1. Set phase to INITIALIZING
        2. Initialize config and event bus
        3. Connect database
        4. Connect MT5 (if enabled)
        5. Initialize browser (if enabled)
        6. Start all agents in registered order
        7. Set phase to RUNNING
        8. Enter main loop
        """
        self._state.set_phase(SystemPhase.INITIALIZING)
        self._logger.info("=" * 60)
        self._logger.info("  NEXUS AUTO SYSTEM - Starting")
        self._logger.info("=" * 60)
        self._logger.info(self._config.summary())

        startup_errors = []

        # Step 1: Database
        try:
            self._init_database()
        except Exception as e:
            startup_errors.append(f"Database: {e}")
            self._logger.error(f"Database init failed: {e}")

        # Step 2: MT5
        try:
            if self._config.mt5.enabled:
                self._connect_mt5()
        except Exception as e:
            startup_errors.append(f"MT5: {e}")
            self._logger.error(f"MT5 connection failed: {e}")

        # Step 3: Browser
        try:
            if self._config.browser.enabled:
                self._init_browser()
        except Exception as e:
            startup_errors.append(f"Browser: {e}")
            self._logger.warning(f"Browser init failed (non-critical): {e}")

        # Step 4: Start agents
        for agent_name in self._start_order:
            if self._shutdown_requested:
                break
            agent = self._agents[agent_name]
            try:
                agent.start()
            except Exception as e:
                startup_errors.append(f"Agent '{agent_name}': {e}")
                self._logger.error(f"Failed to start agent '{agent_name}': {e}")

        # Step 5: Go running
        self._state.set_phase(SystemPhase.RUNNING)
        self._running = True
        self._logger.info("=" * 60)
        self._logger.info(f"  NEXUS ONLINE - {len(self._agents)} agents registered")
        if startup_errors:
            self._logger.warning(f"  Startup errors ({len(startup_errors)}):")
            for err in startup_errors:
                self._logger.warning(f"    - {err}")
        self._logger.info("=" * 60)

        # Publish startup event
        self._event_bus.publish_simple(
            EventType.SYSTEM_STARTUP,
            data={
                "agents_started": list(self._agents.keys()),
                "errors": startup_errors,
            },
            source="system_manager",
        )

    # ─── Main Loop ────────────────────────────────────────────────

    def run(self) -> None:
        """
        Run the main system loop. Blocks until shutdown.
        Calls on_tick() for each agent at its configured interval.
        """
        if not self._running:
            self.start_all()

        self._logger.info("Entering main loop...")
        self._loop = asyncio.new_event_loop()

        try:
            self._loop.run_until_complete(self._main_loop_async())
        except KeyboardInterrupt:
            self._logger.info("KeyboardInterrupt received")
        finally:
            self._loop.close()
            self.stop_all()

    async def _main_loop_async(self) -> None:
        """Async main loop that ticks agents at their intervals."""
        last_ticks: Dict[str, float] = {name: 0.0 for name in self._agents}
        heartbeat_interval = 30.0  # seconds
        last_heartbeat = time.time()

        while not self._shutdown_requested:
            now = time.time()

            # Tick each agent if its interval has elapsed
            for name, agent in self._agents.items():
                if not agent.is_running():
                    continue
                if now - last_ticks[name] >= agent.tick_interval:
                    try:
                        agent.on_tick()
                        last_ticks[name] = now
                    except Exception as e:
                        self._state.record_error(name, str(e))
                        self._logger.error(f"Agent '{name}' tick error: {e}")

            # Periodic heartbeat
            if now - last_heartbeat >= heartbeat_interval:
                self._state.record_heartbeat()
                last_heartbeat = now

            # Sleep to avoid busy-waiting
            await asyncio.sleep(0.1)

    # ─── Shutdown ─────────────────────────────────────────────────

    def stop_all(self) -> None:
        """Gracefully stop all agents and the system."""
        self._state.set_phase(SystemPhase.SHUTTING_DOWN)
        self._running = False
        self._shutdown_requested = True

        self._logger.info("Shutting down agents...")
        # Stop in reverse order
        for agent_name in reversed(self._start_order):
            agent = self._agents.get(agent_name)
            if agent and agent.is_running():
                try:
                    agent.stop()
                except Exception as e:
                    self._logger.error(f"Error stopping '{agent_name}': {e}")

        # Disconnect services
        try:
            self._disconnect_mt5()
        except Exception:
            pass

        try:
            self._close_browser()
        except Exception:
            pass

        self._event_bus.publish_simple(
            EventType.SYSTEM_SHUTDOWN,
            data={"uptime": self._state.uptime_seconds},
            source="system_manager",
        )
        self._logger.info("NEXUS AUTO SYSTEM shutdown complete")

    def _signal_handler(self, signum, frame):
        """Handle OS signals for graceful shutdown."""
        sig_name = sig.Signals(signum).name
        self._logger.info(f"Received signal: {sig_name}")
        self._shutdown_requested = True

    # ─── Service Initialization (to be connected by concrete impl) ─

    def _init_database(self) -> None:
        """Initialize database connection."""
        from database.repositories import DatabaseManager
        db = DatabaseManager()
        db.initialize()
        self._state.set_connection("database", ConnectionState.CONNECTED)
        self._logger.info("Database connected")

    def _connect_mt5(self) -> None:
        """Connect to MetaTrader 5."""
        from trading.broker.mt5_connector import MT5Connector
        mt5 = MT5Connector()
        mt5.connect()
        self._state.set_connection("mt5", mt5.get_state())
        self._logger.info(f"MT5 connected: {mt5.get_state().value}")

    def _disconnect_mt5(self) -> None:
        """Disconnect from MetaTrader 5."""
        from trading.broker.mt5_connector import MT5Connector
        mt5 = MT5Connector()
        mt5.disconnect()
        self._state.set_connection("mt5", ConnectionState.DISCONNECTED)

    def _init_browser(self) -> None:
        """Initialize browser automation."""
        from browser.chrome_manager import ChromeManager
        chrome = ChromeManager()
        chrome.launch()
        self._state.set_connection("browser", ConnectionState.CONNECTED)
        self._logger.info("Browser initialized")

    def _close_browser(self) -> None:
        """Close browser."""
        from browser.chrome_manager import ChromeManager
        chrome = ChromeManager()
        chrome.close()
        self._state.set_connection("browser", ConnectionState.DISCONNECTED)

    # ─── Status ───────────────────────────────────────────────────

    def get_status(self) -> Dict[str, Any]:
        """Get full system status for dashboard/API."""
        return {
            **self._state.get_snapshot(),
            "event_bus_stats": self._event_bus.get_stats(),
            "agents_registered": list(self._agents.keys()),
            "start_order": self._start_order,
        }

    def get_agent(self, name: str) -> Optional[BaseAgent]:
        """Get a registered agent by name."""
        return self._agents.get(name)
