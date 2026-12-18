# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""NEXUS AUTO SYSTEM - Event Type Catalog

Formal event schema catalog that supplements the EventType enum in event_bus.py.
This module provides:

1. Event type string constants organized by domain category
2. A combined ALL_EVENT_TYPES list
3. EVENT_REQUIRED_FIELDS: a dict mapping each event type string to its
   minimum required payload fields (schema enforcement)

String values match the EventType enum values in event_bus.py where applicable.
Additional event types beyond the enum are included here for forward compatibility.
"""


# ─── Individual Event Type Constants ──────────────────────────────────

# System lifecycle
SYSTEM_STARTED = "system.startup"
SYSTEM_STOPPED = "system.shutdown"
SYSTEM_ERROR = "system.error"
SYSTEM_HEARTBEAT = "system.heartbeat"
EMERGENCY_STOP = "system.emergency_stop"

# Market data
MARKET_TICK = "market.tick"
MARKET_CANDLE = "market.candle"
MARKET_SPREAD = "market.spread"
MARKET_SESSION_OPEN = "market.session.open"
MARKET_SESSION_CLOSE = "market.session.close"
MARKET_DATA_UPDATED = "market.data.updated"

# Trading signals
SIGNAL_GENERATED = "signal.generated"
SIGNAL_EXPIRED = "signal.expired"
SIGNAL_CANCELLED = "signal.cancelled"

# Risk events
RISK_CHECK_REQUESTED = "risk.check.request"
RISK_APPROVED = "risk.approved"
RISK_REJECTED = "risk.rejected"
RISK_WARNING = "risk.warning"
RISK_LIMIT_BREACHED = "risk.limit.breached"

# Execution events
ORDER_REQUESTED = "execution.request"
ORDER_SUBMITTED = "execution.submitted"
ORDER_FILLED = "execution.filled"
ORDER_FAILED = "execution.failed"
ORDER_PARTIAL = "execution.partial"

# Position events
POSITION_OPENED = "position.opened"
POSITION_UPDATED = "position.modified"
POSITION_CLOSED = "position.closed"
POSITION_PNL_UPDATE = "position.pnl.update"

# Portfolio events
PORTFOLIO_UPDATE = "portfolio.update"
DRAWDOWN_WARNING = "portfolio.drawdown"
DAILY_LOSS_WARNING = "portfolio.daily.loss"

# Strategy events
STRATEGY_ENABLED = "strategy.enabled"
STRATEGY_DISABLED = "strategy.disabled"
STRATEGY_ERROR = "strategy.error"

# Agent events
AGENT_STARTED = "agent.started"
AGENT_STOPPED = "agent.stopped"
AGENT_FAILED = "agent.error"

# Browser events
BROWSER_STARTED = "browser.started"
BROWSER_FAILED = "browser.failed"

# Dashboard events
DASHBOARD_UPDATE = "dashboard.update"

# AI events
AI_PREDICTION_CREATED = "ai.prediction.created"

# Notification events
NOTIFICATION_SENT = "alert.notification"


# ─── Event Category Lists ─────────────────────────────────────────────

SYSTEM_EVENTS: list = [
    SYSTEM_STARTED,
    SYSTEM_STOPPED,
    SYSTEM_ERROR,
    SYSTEM_HEARTBEAT,
    EMERGENCY_STOP,
]

MARKET_EVENTS: list = [
    MARKET_TICK,
    MARKET_CANDLE,
    MARKET_SPREAD,
    MARKET_SESSION_OPEN,
    MARKET_SESSION_CLOSE,
    MARKET_DATA_UPDATED,
]

SIGNAL_EVENTS: list = [
    SIGNAL_GENERATED,
    SIGNAL_EXPIRED,
    SIGNAL_CANCELLED,
]

RISK_EVENTS: list = [
    RISK_CHECK_REQUESTED,
    RISK_APPROVED,
    RISK_REJECTED,
    RISK_WARNING,
    RISK_LIMIT_BREACHED,
]

EXECUTION_EVENTS: list = [
    ORDER_REQUESTED,
    ORDER_SUBMITTED,
    ORDER_FILLED,
    ORDER_FAILED,
    ORDER_PARTIAL,
]

POSITION_EVENTS: list = [
    POSITION_OPENED,
    POSITION_UPDATED,
    POSITION_CLOSED,
    POSITION_PNL_UPDATE,
]

PORTFOLIO_EVENTS: list = [
    PORTFOLIO_UPDATE,
    DRAWDOWN_WARNING,
    DAILY_LOSS_WARNING,
]

STRATEGY_EVENTS: list = [
    STRATEGY_ENABLED,
    STRATEGY_DISABLED,
    STRATEGY_ERROR,
]

AGENT_EVENTS: list = [
    AGENT_STARTED,
    AGENT_STOPPED,
    AGENT_FAILED,
]

BROWSER_EVENTS: list = [
    BROWSER_STARTED,
    BROWSER_FAILED,
]

DASHBOARD_EVENTS: list = [
    DASHBOARD_UPDATE,
]

AI_EVENTS: list = [
    AI_PREDICTION_CREATED,
]

NOTIFICATION_EVENTS: list = [
    NOTIFICATION_SENT,
]


# ─── Combined List ─────────────────────────────────────────────────────

ALL_EVENT_TYPES: list = (
    SYSTEM_EVENTS
    + MARKET_EVENTS
    + SIGNAL_EVENTS
    + RISK_EVENTS
    + EXECUTION_EVENTS
    + POSITION_EVENTS
    + PORTFOLIO_EVENTS
    + STRATEGY_EVENTS
    + AGENT_EVENTS
    + BROWSER_EVENTS
    + DASHBOARD_EVENTS
    + AI_EVENTS
    + NOTIFICATION_EVENTS
)


# ─── Required Payload Fields (Minimum Schema) ─────────────────────────

EVENT_REQUIRED_FIELDS: dict = {
    # System
    SYSTEM_STARTED: ["version", "config_path"],
    SYSTEM_STOPPED: ["reason"],
    SYSTEM_ERROR: ["error_message", "error_level"],
    SYSTEM_HEARTBEAT: [],
    EMERGENCY_STOP: ["reason", "trigger"],

    # Market
    MARKET_TICK: ["symbol", "price", "volume"],
    MARKET_CANDLE: ["symbol", "timeframe", "open", "high", "low", "close", "volume"],
    MARKET_SPREAD: ["symbol", "bid", "ask"],
    MARKET_SESSION_OPEN: ["session", "symbol"],
    MARKET_SESSION_CLOSE: ["session", "symbol"],
    MARKET_DATA_UPDATED: ["symbol", "data_type"],

    # Signals
    SIGNAL_GENERATED: ["symbol", "direction", "strategy", "confidence"],
    SIGNAL_EXPIRED: ["signal_id", "symbol"],
    SIGNAL_CANCELLED: ["signal_id", "symbol", "reason"],

    # Risk
    RISK_CHECK_REQUESTED: ["signal_id", "symbol", "order_size", "order_type"],
    RISK_APPROVED: ["signal_id", "approved_size"],
    RISK_REJECTED: ["signal_id", "reason"],
    RISK_WARNING: ["type", "value", "threshold"],
    RISK_LIMIT_BREACHED: ["limit_type", "current_value", "limit_value"],

    # Execution
    ORDER_REQUESTED: ["signal_id", "symbol", "side", "quantity", "order_type"],
    ORDER_SUBMITTED: ["signal_id", "order_id", "symbol", "side"],
    ORDER_FILLED: ["order_id", "symbol", "filled_quantity", "filled_price"],
    ORDER_FAILED: ["order_id", "symbol", "error", "reason"],
    ORDER_PARTIAL: ["order_id", "symbol", "filled_quantity", "remaining_quantity"],

    # Positions
    POSITION_OPENED: ["symbol", "side", "quantity", "entry_price"],
    POSITION_UPDATED: ["symbol", "modification_type"],
    POSITION_CLOSED: ["symbol", "side", "quantity", "exit_price", "pnl"],
    POSITION_PNL_UPDATE: ["symbol", "unrealized_pnl"],

    # Portfolio
    PORTFOLIO_UPDATE: ["total_value", "total_pnl"],
    DRAWDOWN_WARNING: ["current_drawdown", "max_drawdown", "threshold"],
    DAILY_LOSS_WARNING: ["daily_loss", "daily_loss_limit"],

    # Strategy
    STRATEGY_ENABLED: ["strategy_name"],
    STRATEGY_DISABLED: ["strategy_name", "reason"],
    STRATEGY_ERROR: ["strategy_name", "error"],

    # Agent
    AGENT_STARTED: ["agent_name", "agent_type"],
    AGENT_STOPPED: ["agent_name", "reason"],
    AGENT_FAILED: ["agent_name", "error"],

    # Browser
    BROWSER_STARTED: ["browser_id", "url"],
    BROWSER_FAILED: ["browser_id", "error"],

    # Dashboard
    DASHBOARD_UPDATE: ["component", "data"],

    # AI
    AI_PREDICTION_CREATED: ["model_name", "symbol", "prediction", "confidence"],

    # Notification
    NOTIFICATION_SENT: ["level", "message", "source"],
}
