# free signals: https://194-242-56-10.sslip.io/m/gh
"""NEXUS AUTO SYSTEM - Redis Bridge

Publishes system events to Redis pub/sub so the Node.js real-time gateway
can consume them and distribute to WebSocket clients.

Flow: Python EventBus -> RedisBridge -> Redis PUB/SUB -> Node.js Gateway -> WebSocket -> Next.js
"""

import json
import logging
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class RedisBridge:
    """Bridges EventBus events to Redis pub/sub.
    
    Subscribes to all important EventBus event types and republishes
    them as JSON to a Redis channel for the Node.js gateway.
    """
    
    _instance: Optional["RedisBridge"] = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        
        self._redis = None
        self._channel = "nexus:events"
        self._enabled = False
        self._stats = {"published": 0, "errors": 0}
        self._event_types_to_bridge = []
        logger.info("RedisBridge initialized")
    
    def initialize(self, redis_host: str = "localhost", redis_port: int = 6379,
                    channel: str = "nexus:events") -> None:
        """Connect to Redis and subscribe to EventBus."""
        self._channel = channel
        try:
            import redis
            self._redis = redis.Redis(host=redis_host, port=redis_port,
                                       decode_responses=True, socket_timeout=5)
            self._redis.ping()  # Test connection
            self._enabled = True
            logger.info(f"RedisBridge connected to {redis_host}:{redis_port}")
        except Exception as e:
            logger.warning(f"Redis not available ({e}), real-time gateway disabled")
            self._enabled = False
            return
        
        # Subscribe to all important event types
        from core.event_bus import EventBus, EventType, get_event_bus
        bus = get_event_bus()
        
        # Bridge these event types
        event_types = [
            EventType.SIGNAL_GENERATED, EventType.RISK_APPROVED, EventType.RISK_REJECTED,
            EventType.EXECUTION_FILLED, EventType.EXECUTION_FAILED,
            EventType.POSITION_OPENED, EventType.POSITION_CLOSED, EventType.POSITION_MODIFIED,
            EventType.PORTFOLIO_UPDATE, EventType.PORTFOLIO_DRAWDOWN, EventType.PORTFOLIO_DAILY_LOSS,
            EventType.RISK_LIMIT_BREACHED, EventType.RISK_WARNING,
            EventType.AGENT_STARTED, EventType.AGENT_STOPPED, EventType.AGENT_ERROR,
            EventType.SYSTEM_STARTUP, EventType.SYSTEM_SHUTDOWN, EventType.SYSTEM_ERROR,
            EventType.SYSTEM_HEARTBEAT, EventType.MARKET_CANDLE,
        ]
        
        bus.subscribe_many(event_types, self._on_event)
        self._event_types_to_bridge = event_types
        logger.info(f"RedisBridge subscribed to {len(event_types)} event types")
    
    def _on_event(self, event) -> None:
        """Handle an EventBus event and publish to Redis."""
        if not self._enabled or not self._redis:
            return
        try:
            from core.event_schema import EventSchema
            schema_event = EventSchema.create(
                event_type=event.type.value,
                source=event.source,
                payload=event.data,
                correlation_id=event.data.get("correlation_id", ""),
            )
            self._redis.publish(self._channel, json.dumps(schema_event.to_dict()))
            self._stats["published"] += 1
        except Exception as e:
            self._stats["errors"] += 1
            logger.debug(f"Redis publish error: {e}")
    
    def shutdown(self) -> None:
        """Disconnect from Redis."""
        if self._redis:
            try:
                self._redis.close()
            except Exception:
                pass
            self._enabled = False
            logger.info("RedisBridge shut down")
    
    def get_stats(self) -> Dict[str, Any]:
        return {**self._stats, "enabled": self._enabled, "channel": self._channel}


def get_redis_bridge() -> RedisBridge:
    return RedisBridge()
