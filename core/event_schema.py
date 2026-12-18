# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""NEXUS AUTO SYSTEM - Event Schema

Defines the formal schema for all system events.
Every important event must contain: event_id, event_type, timestamp, source, correlation_id, payload.
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from .event_types import EVENT_REQUIRED_FIELDS


@dataclass
class EventSchema:
    """Formal schema for a NEXUS system event.
    
    Every event MUST have:
    - event_id: Unique identifier (UUID-based)
    - event_type: Type string from event_types.py
    - timestamp: Unix timestamp (float)
    - source: Component that created the event
    - correlation_id: Groups related events (e.g., signal→risk→execution)
    - payload: Event-specific data
    """
    event_id: str = field(default_factory=lambda: f"evt-{uuid.uuid4().hex[:12]}")
    event_type: str = ""
    timestamp: float = field(default_factory=time.time)
    source: str = ""
    correlation_id: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    
    def validate(self) -> List[str]:
        """Validate this event against the schema. Returns list of errors."""
        errors = []
        if not self.event_type:
            errors.append("Missing event_type")
        if not self.source:
            errors.append("Missing source")
        if not self.event_id:
            errors.append("Missing event_id")
        # Check required payload fields
        required = EVENT_REQUIRED_FIELDS.get(self.event_type, [])
        for field_name in required:
            if field_name not in self.payload:
                errors.append(f"Missing required payload field: {field_name}")
        return errors
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "source": self.source,
            "correlation_id": self.correlation_id,
            "payload": self.payload,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EventSchema":
        return cls(
            event_id=data.get("event_id", ""),
            event_type=data.get("event_type", ""),
            timestamp=data.get("timestamp", time.time()),
            source=data.get("source", ""),
            correlation_id=data.get("correlation_id", ""),
            payload=data.get("payload", {}),
        )
    
    @classmethod
    def create(cls, event_type: str, source: str, payload: Dict[str, Any] = None,
               correlation_id: str = "") -> "EventSchema":
        return cls(
            event_type=event_type,
            source=source,
            payload=payload or {},
            correlation_id=correlation_id or f"corr-{uuid.uuid4().hex[:8]}",
        )
