# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Event Bus

Decoupled inter-agent communication via async/sync event bus.
Agents publish events; other agents subscribe without knowing each other.
Supports both synchronous and asynchronous handlers.
"""

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Coroutine, Dict, List, Optional, Set
from threading import Lock

logger = logging.getLogger(__name__)


# ─── Event Types ───────────────────────────────────────────────────

class EventType(str, Enum):
    """All system event types, organized by domain."""
    
    # System lifecycle
    SYSTEM_STARTUP = "system.startup"
    SYSTEM_SHUTDOWN = "system.shutdown"
    SYSTEM_ERROR = "system.error"
    SYSTEM_HEARTBEAT = "system.heartbeat"
    
    # Market data
    MARKET_TICK = "market.tick"
    MARKET_CANDLE = "market.candle"
    MARKET_SPREAD = "market.spread"
    MARKET_SESSION_OPEN = "market.session.open"
    MARKET_SESSION_CLOSE = "market.session.close"
    
    # Trading signals
    SIGNAL_GENERATED = "signal.generated"
    SIGNAL_EXPIRED = "signal.expired"
    SIGNAL_CANCELLED = "signal.cancelled"
    
    # Risk events
    RISK_CHECK_REQUEST = "risk.check.request"
    RISK_APPROVED = "risk.approved"
    RISK_REJECTED = "risk.rejected"
    RISK_WARNING = "risk.warning"
    RISK_LIMIT_BREACHED = "risk.limit.breached"
    
    # Execution events
    EXECUTION_REQUEST = "execution.request"
    EXECUTION_FILLED = "execution.filled"
    EXECUTION_FAILED = "execution.failed"
    EXECUTION_PARTIAL = "execution.partial"
    
    # Position events
    POSITION_OPENED = "position.opened"
    POSITION_CLOSED = "position.closed"
    POSITION_MODIFIED = "position.modified"
    POSITION_PNL_UPDATE = "position.pnl.update"
    
    # Portfolio events
    PORTFOLIO_UPDATE = "portfolio.update"
    PORTFOLIO_DRAWDOWN = "portfolio.drawdown"
    PORTFOLIO_DAILY_LOSS = "portfolio.daily.loss"
    
    # Strategy events
    STRATEGY_ENABLED = "strategy.enabled"
    STRATEGY_DISABLED = "strategy.disabled"
    STRATEGY_ERROR = "strategy.error"
    
    # Agent events
    AGENT_STARTED = "agent.started"
    AGENT_STOPPED = "agent.stopped"
    AGENT_ERROR = "agent.error"
    
    # External / Browser
    NEWS_ALERT = "external.news"
    CALENDAR_EVENT = "external.calendar"
    SOCIAL_SIGNAL = "external.social"
    
    # Dashboard
    DASHBOARD_UPDATE = "dashboard.update"
    ALERT_NOTIFICATION = "alert.notification"


@dataclass
class Event:
    """Immutable event payload carried across the bus."""
    type: EventType
    data: Dict[str, Any] = field(default_factory=dict)
    source: str = ""
    timestamp: float = field(default_factory=time.time)
    id: str = ""
    
    def __post_init__(self):
        if not self.id:
            import uuid
            self.id = f"{self.type.value}-{uuid.uuid4().hex[:8]}"


type HandlerFunc = Callable[[Event], None]
type AsyncHandlerFunc = Callable[[Event], Coroutine[Any, Any, None]]
type AnyHandler = Callable[[Event], Any]


# ─── Event Bus ─────────────────────────────────────────────────────

class EventBus:
    """
    Central event bus for inter-agent communication.
    
    - Agents SUBSCRIBE to event types they care about.
    - Agents PUBLISH events to the bus.
    - No agent needs to import or reference another agent directly.
    
    Thread-safe. Supports both sync and async handlers.
    """

    _instance: Optional["EventBus"] = None

    def __new__(cls) -> "EventBus":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._subscribers: Dict[EventType, List[AnyHandler]] = defaultdict(list)
        self._lock = Lock()
        self._event_log: List[Event] = []
        self._max_log_size: int = 1000
        self._stats = {"published": 0, "delivered": 0, "errors": 0}
        logger.info("EventBus initialized")

    # ─── Subscribe / Unsubscribe ─────────────────────────────────

    def subscribe(self, event_type: EventType, handler: AnyHandler) -> None:
        """Register a handler for a specific event type."""
        with self._lock:
            # Prevent duplicate subscriptions
            handlers = self._subscribers[event_type]
            if handler not in handlers:
                handlers.append(handler)
                logger.debug(f"Subscribed: {handler.__qualname__} -> {event_type.value}")

    def unsubscribe(self, event_type: EventType, handler: AnyHandler) -> None:
        """Remove a handler for a specific event type."""
        with self._lock:
            handlers = self._subscribers[event_type]
            if handler in handlers:
                handlers.remove(handler)
                logger.debug(f"Unsubscribed: {handler.__qualname__} from {event_type.value}")

    def subscribe_many(self, event_types: List[EventType], handler: AnyHandler) -> None:
        """Subscribe a single handler to multiple event types at once."""
        for et in event_types:
            self.subscribe(et, handler)

    # ─── Publish ─────────────────────────────────────────────────

    def publish(self, event: Event) -> int:
        """
        Publish an event to all registered subscribers.
        Returns the number of handlers that were notified.
        """
        with self._lock:
            handlers = list(self._subscribers.get(event.type, []))
            # Also notify wildcard subscribers (EventType matching by prefix)
            wildcard_handlers = []
            for et_type, et_handlers in self._subscribers.items():
                if et_type not in self._subscribers or et_type == event.type:
                    continue
                if event.type.value.startswith(et_type.value):
                    wildcard_handlers.extend(et_handlers)
            handlers.extend(wildcard_handlers)

        self._stats["published"] += 1
        self._log_event(event)

        delivered = 0
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    # Schedule async handler in running event loop
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(self._safe_async_call(handler, event))
                        delivered += 1
                    except RuntimeError:
                        # No event loop running - log warning
                        logger.warning(
                            f"Async handler {handler.__qualname__} skipped "
                            f"(no event loop): {event.type.value}"
                        )
                else:
                    handler(event)
                    delivered += 1
            except Exception as e:
                self._stats["errors"] += 1
                logger.error(
                    f"Handler error in {handler.__qualname__} "
                    f"for {event.type.value}: {e}"
                )

        self._stats["delivered"] += delivered
        return delivered

    def publish_simple(self, event_type: EventType, data: Dict[str, Any] = None,
                       source: str = "") -> int:
        """Convenience: create and publish an event in one call."""
        event = Event(type=event_type, data=data or {}, source=source)
        return self.publish(event)

    async def _safe_async_call(self, handler: AsyncHandlerFunc, event: Event) -> None:
        """Wrapper to safely call async handlers with error handling."""
        try:
            await handler(event)
        except Exception as e:
            self._stats["errors"] += 1
            logger.error(
                f"Async handler error in {handler.__qualname__} "
                f"for {event.type.value}: {e}"
            )

    # ─── Event History ───────────────────────────────────────────

    def _log_event(self, event: Event) -> None:
        """Store event in the rolling history buffer."""
        self._event_log.append(event)
        if len(self._event_log) > self._max_log_size:
            self._event_log = self._event_log[-self._max_log_size:]

    def get_recent_events(self, event_type: Optional[EventType] = None,
                          limit: int = 50) -> List[Event]:
        """Retrieve recent events, optionally filtered by type."""
        events = self._event_log
        if event_type:
            events = [e for e in events if e.type == event_type]
        return events[-limit:]

    def get_stats(self) -> Dict[str, int]:
        """Return event bus statistics."""
        return {
            **self._stats,
            "active_subscriptions": sum(len(h) for h in self._subscribers.values()),
            "event_types_registered": len(self._subscribers),
            "history_size": len(self._event_log),
        }

    def clear(self) -> None:
        """Clear all subscriptions and event history."""
        with self._lock:
            self._subscribers.clear()
            self._event_log.clear()
            self._stats = {"published": 0, "delivered": 0, "errors": 0}
        logger.info("EventBus cleared")


# ─── Global singleton accessor ────────────────────────────────────
def get_event_bus() -> EventBus:
    return EventBus()
