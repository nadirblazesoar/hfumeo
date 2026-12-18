# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - State Manager

Centralized system state management. Provides a single source of truth
for system status, trading state, and inter-module shared state.
All state changes are published as events.
"""

import logging
import threading
import time
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from .event_bus import EventBus, EventType, Event, get_event_bus

logger = logging.getLogger(__name__)


class SystemPhase(str, Enum):
    """System operational phases."""
    INITIALIZING = "initializing"
    RUNNING = "running"
    PAUSED = "paused"
    SHUTTING_DOWN = "shutting_down"
    ERROR = "error"
    MAINTENANCE = "maintenance"


class TradingSession(str, Enum):
    """Trading session state."""
    INACTIVE = "inactive"
    PRE_MARKET = "pre_market"
    ACTIVE = "active"
    POST_MARKET = "post_market"
    CLOSED = "closed"


class ConnectionState(str, Enum):
    """External service connection states."""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"
    RECONNECTING = "reconnecting"


class AgentState(str, Enum):
    """Individual agent lifecycle states."""
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"


class SystemStateManager:
    """
    Central state manager for the entire NEXUS system.
    
    Holds:
    - System phase (init, running, paused, etc.)
    - Per-agent status
    - Connection states (MT5, browser, database)
    - Trading session info
    - Shared runtime data (active positions, signals, etc.)
    
    All state changes emit events so agents can react.
    Thread-safe via internal lock.
    """

    _instance: Optional["SystemStateManager"] = None

    def __new__(cls) -> "SystemStateManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._lock = threading.RLock()
        self._bus: EventBus = get_event_bus()

        # System-level state
        self._phase: SystemPhase = SystemPhase.INITIALIZING
        self._start_time: Optional[float] = None
        self._uptime: float = 0.0
        self._last_heartbeat: float = time.time()
        self._errors: List[Dict[str, Any]] = []
        self._max_errors = 500

        # Agent states
        self._agent_states: Dict[str, AgentState] = {}

        # Connection states
        self._connections: Dict[str, ConnectionState] = {
            "mt5": ConnectionState.DISCONNECTED,
            "database": ConnectionState.DISCONNECTED,
            "browser": ConnectionState.DISCONNECTED,
            "dashboard": ConnectionState.DISCONNECTED,
        }

        # Trading session
        self._trading_session: TradingSession = TradingSession.INACTIVE
        self._active_symbols: Set[str] = set()
        self._active_strategies: Set[str] = set()
        self._open_positions: Dict[str, Dict] = {}  # ticket -> position data
        self._pending_signals: Dict[str, Dict] = {}  # signal_id -> signal data

        # Risk state
        self._daily_pnl: float = 0.0
        self._current_drawdown_pct: float = 0.0
        self._risk_paused: bool = False

        # Performance snapshots
        self._performance_snapshot: Dict[str, Any] = {}

        logger.info("SystemStateManager initialized")

    # ─── System Phase ─────────────────────────────────────────────

    @property
    def phase(self) -> SystemPhase:
        return self._phase

    def set_phase(self, new_phase: SystemPhase) -> None:
        old = self._phase
        with self._lock:
            self._phase = new_phase
            if new_phase == SystemPhase.RUNNING and self._start_time is None:
                self._start_time = time.time()
        logger.info(f"Phase: {old.value} -> {new_phase.value}")
        self._bus.publish_simple(
            EventType.SYSTEM_STARTUP if new_phase == SystemPhase.RUNNING
            else EventType.SYSTEM_SHUTDOWN if new_phase == SystemPhase.SHUTTING_DOWN
            else EventType.SYSTEM_ERROR if new_phase == SystemPhase.ERROR
            else EventType.SYSTEM_HEARTBEAT,
            data={"old_phase": old.value, "new_phase": new_phase.value},
            source="state_manager",
        )

    # ─── Uptime / Heartbeat ───────────────────────────────────────

    @property
    def uptime_seconds(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    def record_heartbeat(self) -> None:
        self._last_heartbeat = time.time()
        self._bus.publish_simple(
            EventType.SYSTEM_HEARTBEAT,
            data={"uptime": self.uptime_seconds},
            source="state_manager",
        )

    @property
    def last_heartbeat(self) -> float:
        return self._last_heartbeat

    # ─── Agent States ─────────────────────────────────────────────

    def set_agent_state(self, agent_name: str, state: AgentState) -> None:
        with self._lock:
            old = self._agent_states.get(agent_name)
            self._agent_states[agent_name] = state
        if old != state:
            logger.info(f"Agent {agent_name}: {old.value if old else 'unknown'} -> {state.value}")
            self._bus.publish_simple(
                EventType.AGENT_STARTED if state == AgentState.RUNNING
                else EventType.AGENT_STOPPED if state == AgentState.STOPPED
                else EventType.AGENT_ERROR,
                data={"agent": agent_name, "state": state.value},
                source="state_manager",
            )

    def get_agent_state(self, agent_name: str) -> AgentState:
        return self._agent_states.get(agent_name, AgentState.STOPPED)

    def get_all_agent_states(self) -> Dict[str, str]:
        with self._lock:
            return {k: v.value for k, v in self._agent_states.items()}

    # ─── Connections ──────────────────────────────────────────────

    def set_connection(self, name: str, state: ConnectionState) -> None:
        with self._lock:
            old = self._connections.get(name)
            self._connections[name] = state
        if old != state:
            logger.info(f"Connection {name}: {old.value if old else 'unknown'} -> {state.value}")

    def get_connection(self, name: str) -> ConnectionState:
        return self._connections.get(name, ConnectionState.DISCONNECTED)

    def get_all_connections(self) -> Dict[str, str]:
        with self._lock:
            return {k: v.value for k, v in self._connections.items()}

    # ─── Trading Session ──────────────────────────────────────────

    def set_trading_session(self, session: TradingSession) -> None:
        with self._lock:
            self._trading_session = session
        logger.info(f"Trading session: {session.value}")
        self._bus.publish_simple(
            EventType.MARKET_SESSION_OPEN if session == TradingSession.ACTIVE
            else EventType.MARKET_SESSION_CLOSE,
            data={"session": session.value},
            source="state_manager",
        )

    @property
    def trading_session(self) -> TradingSession:
        return self._trading_session

    # ─── Active Symbols / Strategies ──────────────────────────────

    def add_active_symbol(self, symbol: str) -> None:
        with self._lock:
            self._active_symbols.add(symbol)

    def remove_active_symbol(self, symbol: str) -> None:
        with self._lock:
            self._active_symbols.discard(symbol)

    @property
    def active_symbols(self) -> Set[str]:
        with self._lock:
            return set(self._active_symbols)

    def set_active_strategies(self, strategies: List[str]) -> None:
        with self._lock:
            self._active_strategies = set(strategies)

    @property
    def active_strategies(self) -> Set[str]:
        with self._lock:
            return set(self._active_strategies)

    # ─── Open Positions ───────────────────────────────────────────

    def update_position(self, ticket: str, data: Dict) -> None:
        with self._lock:
            self._open_positions[ticket] = data
        self._bus.publish_simple(
            EventType.POSITION_PNL_UPDATE,
            data={"ticket": ticket, **data},
            source="state_manager",
        )

    def remove_position(self, ticket: str) -> None:
        with self._lock:
            self._open_positions.pop(ticket, None)

    @property
    def open_positions(self) -> Dict[str, Dict]:
        with self._lock:
            return dict(self._open_positions)

    @property
    def open_position_count(self) -> int:
        with self._lock:
            return len(self._open_positions)

    # ─── Pending Signals ──────────────────────────────────────────

    def add_pending_signal(self, signal_id: str, data: Dict) -> None:
        with self._lock:
            self._pending_signals[signal_id] = data

    def remove_pending_signal(self, signal_id: str) -> None:
        with self._lock:
            self._pending_signals.pop(signal_id, None)

    @property
    def pending_signals(self) -> Dict[str, Dict]:
        with self._lock:
            return dict(self._pending_signals)

    # ─── Risk State ───────────────────────────────────────────────

    @property
    def daily_pnl(self) -> float:
        return self._daily_pnl

    def update_daily_pnl(self, pnl: float) -> None:
        self._daily_pnl = pnl
        if pnl < 0:
            self._bus.publish_simple(
                EventType.PORTFOLIO_DAILY_LOSS,
                data={"daily_pnl": pnl, "pct": 0},
                source="state_manager",
            )

    @property
    def current_drawdown_pct(self) -> float:
        return self._current_drawdown_pct

    def update_drawdown(self, pct: float) -> None:
        self._current_drawdown_pct = pct
        if pct > 5.0:  # warning threshold
            self._bus.publish_simple(
                EventType.PORTFOLIO_DRAWDOWN,
                data={"drawdown_pct": pct},
                source="state_manager",
            )

    @property
    def risk_paused(self) -> bool:
        return self._risk_paused

    def set_risk_paused(self, paused: bool, reason: str = "") -> None:
        self._risk_paused = paused
        if paused:
            self._bus.publish_simple(
                EventType.RISK_LIMIT_BREACHED,
                data={"reason": reason},
                source="state_manager",
            )
            logger.warning(f"Risk paused: {reason}")

    # ─── Error Tracking ───────────────────────────────────────────

    def record_error(self, source: str, error: str, level: str = "error") -> None:
        entry = {
            "time": time.time(),
            "source": source,
            "error": error,
            "level": level,
        }
        with self._lock:
            self._errors.append(entry)
            if len(self._errors) > self._max_errors:
                self._errors = self._errors[-self._max_errors:]

    def get_recent_errors(self, limit: int = 20) -> List[Dict]:
        with self._lock:
            return list(self._errors[-limit:])

    # ─── Full System Snapshot ─────────────────────────────────────

    def get_snapshot(self) -> Dict[str, Any]:
        """Return a complete system state snapshot for dashboard/API."""
        return {
            "phase": self._phase.value,
            "uptime_seconds": round(self.uptime_seconds, 1),
            "last_heartbeat": self._last_heartbeat,
            "agents": self.get_all_agent_states(),
            "connections": self.get_all_connections(),
            "trading_session": self._trading_session.value,
            "active_symbols": list(self._active_symbols),
            "active_strategies": list(self._active_strategies),
            "open_positions": self.open_position_count,
            "pending_signals": len(self._pending_signals),
            "daily_pnl": round(self._daily_pnl, 2),
            "drawdown_pct": round(self._current_drawdown_pct, 2),
            "risk_paused": self._risk_paused,
            "recent_errors": len(self._errors),
        }

    def reset(self) -> None:
        """Reset all state (for testing or full restart)."""
        with self._lock:
            self._phase = SystemPhase.INITIALIZING
            self._start_time = None
            self._agent_states.clear()
            self._open_positions.clear()
            self._pending_signals.clear()
            self._active_symbols.clear()
            self._active_strategies.clear()
            self._daily_pnl = 0.0
            self._current_drawdown_pct = 0.0
            self._risk_paused = False
            self._errors.clear()
        logger.info("State manager reset")


# ─── Global singleton accessor ────────────────────────────────────
def get_state_manager() -> SystemStateManager:
    return SystemStateManager()
