# NEXUS AUTO SYSTEM - Architecture

## Overview

Event-driven, loosely-coupled agent architecture for automated forex/gold trading.

## Technology Stack

| Layer | Technology | Purpose |
|-------|-----------|--------|
| Trading Core | Python 3.12 | Strategies, Risk, Execution, MT5 |
| Real-time Gateway | Node.js + TypeScript | Redis → WebSocket bridge |
| Dashboard | Next.js + React | Real-time UI |
| Message Bus | Redis Pub/Sub | Python → Node.js event distribution |
| Database | SQLite (WAL) | Persistent storage |
| Browser Intelligence | DrissionPage | Web scraping |
| API | FastAPI | REST endpoints |

## Architecture Flow

### Trading Flow (Risk-First)

```
Strategy → Signal → Risk Engine (GATEKEEPER) → Execution Engine → MT5
```

No strategy, AI model, browser agent, or dashboard command may bypass the Risk Engine.

### Real-time Event Flow

```
Python Core → EventBus → Redis Bridge → Redis PUB/SUB
                                              ↓
                                    Node.js Gateway (TypeScript)
                                              ↓
                                      WebSocket (port 8901)
                                              ↓
                                    Next.js Dashboard
```

### REST API Flow

```
Next.js Dashboard → FastAPI REST → Python Core
```

## Directory Structure

```
NEXUS-AUTO-SYSTEM/
├── launcher/
│   ├── launcher.py              # System entry point
│   ├── startup_manager.py       # Ordered component initialization
│   └── watchdog.py              # Process health monitoring
├── core/
│   ├── config.py                # ConfigManager (singleton)
│   ├── event_bus.py             # EventBus (singleton)
│   ├── event_types.py           # Event type constants
│   ├── event_schema.py          # Event dataclass definitions
│   ├── state_manager.py         # SystemStateManager (singleton)
│   ├── redis_bridge.py          # RedisBridge (singleton)
│   └── system_manager.py        # SystemManager orchestration
├── agents/
│   ├── trading_agent.py         # Trade lifecycle agent
│   ├── risk_agent.py            # Risk monitoring agent
│   ├── strategy_manager_agent.py# Strategy orchestration
│   ├── market_intelligence_agent.py  # Market data & analysis
│   ├── monitoring_agent.py      # System health monitoring
│   └── social_media_agent.py    # Sentiment from social sources
├── trading/
│   ├── engine/
│   │   ├── signal_engine.py     # Signal generation & validation
│   │   ├── risk_engine.py       # Risk approval chain
│   │   ├── execution_engine.py  # Order submission to MT5
│   │   ├── position_manager.py  # Open position tracking
│   │   └── portfolio_manager.py # Portfolio-level state
│   ├── risk/
│   │   ├── risk_engine.py       # 7-check risk chain
│   │   ├── daily_loss_guard.py  # Daily loss limit enforcement
│   │   ├── drawdown_guard.py    # Max drawdown enforcement
│   │   └── correlation_checker.py # Correlated position check
│   ├── broker/
│   │   └── mt5_connector.py     # MetaTrader 5 bridge
│   └── performance/
│       └── performance_tracker.py # PnL, win rate, metrics
├── strategies/
│   ├── base_strategy.py         # Abstract base class
│   ├── smc_strategy.py          # Smart Money Concepts
│   ├── harmonic_fib_strategy.py # Harmonic + Fibonacci
│   ├── breakout_strategy.py     # Breakout detection
│   ├── mean_reversion_strategy.py # Mean reversion
│   ├── limited_grid_strategy.py # Limited grid trading
│   └── __init__.py              # STRATEGY_REGISTRY
├── market/
│   ├── data_manager.py          # OHLCV data fetching
│   ├── market_structure.py      # Structure analysis (HH/HL/LH/LL)
│   ├── indicators.py            # Technical indicators
│   └── mtf_engine.py            # Multi-timeframe engine
├── ai/
│   ├── feature_engine.py        # Feature extraction for ML
│   ├── signal_model.py          # ML signal confidence
│   ├── meta_labeling.py         # Meta-labeling for strategy selection
│   └── reinforcement/
│       └── strategy_selector.py # RL-based strategy selection
├── browser/
│   ├── chrome_manager.py        # DrissionPage browser lifecycle
│   ├── tradingview.py           # TradingView scraping
│   ├── forexfactory.py          # Forex Factory calendar
│   ├── investing.py             # Investing.com data
│   ├── social_media.py          # Social sentiment scraping
│   └── whatsapp.py              # WhatsApp alert notifications
├── database/
│   ├── models.py                # SQLAlchemy / data models
│   ├── repositories.py          # Data access layer
│   └── nexus.db                 # SQLite database (WAL mode)
├── dashboard/
│   ├── backend/
│   │   ├── main.py              # FastAPI application
│   │   ├── api/                 # REST endpoint modules
│   │   └── websocket/           # WebSocket handlers
│   ├── frontend/
│   │   ├── app/
│   │   │   ├── page.tsx         # Main dashboard page
│   │   │   ├── layout.tsx       # Root layout
│   │   │   ├── globals.css      # Global styles
│   │   │   └── providers.tsx    # Context providers
│   │   ├── components/
│   │   │   ├── SystemStatus.tsx # System health panel
│   │   │   ├── AgentMonitor.tsx # Agent status grid
│   │   │   ├── SignalFeed.tsx   # Live signal stream
│   │   │   ├── PositionTable.tsx # Open positions table
│   │   │   ├── RiskGauge.tsx    # Risk metric gauges
│   │   │   ├── PerformanceChart.tsx # Equity/PnL charts
│   │   │   └── EventLog.tsx     # Event history log
│   │   ├── hooks/
│   │   │   ├── useWebSocket.ts  # WebSocket connection hook
│   │   │   └── useNexusEvents.ts # Event processing hook
│   │   ├── lib/types.ts         # TypeScript type definitions
│   │   ├── types/index.d.ts     # Additional type declarations
│   │   ├── package.json
│   │   ├── next.config.js
│   │   └── tsconfig.json
│   └── realtime/node/
│       ├── src/
│       │   ├── index.ts         # Gateway entry point
│       │   ├── gateway.ts       # Redis → WebSocket bridge
│       │   ├── redis-client.ts  # Redis subscriber
│       │   ├── websocket-server.ts # WS server (port 8901)
│       │   └── types.ts         # Shared type definitions
│       ├── package.json
│       └── tsconfig.json
├── config/
│   ├── system.yaml              # System-level configuration
│   ├── strategies.yaml          # Strategy parameters
│   └── risk.yaml                # Risk limits & thresholds
├── tests/
│   ├── test_core.py             # Core infrastructure tests
│   ├── test_trading.py          # Trading pipeline tests
│   ├── test_negative.py         # Negative/rejection path tests
│   └── backtest_strategies.py   # Strategy backtesting harness
├── requirements.txt
└── launcher.py
```

## Core Components

### Singletons (Acceptable)

These are true singletons — one instance shared across the entire process lifetime:

- **ConfigManager** (`core/config.py`) — Loads and serves YAML configuration
- **EventBus** (`core/event_bus.py`) — Central pub/sub for all inter-component communication
- **SystemStateManager** (`core/state_manager.py`) — Tracks system-wide state (mode, agents, health)
- **DatabaseManager** — SQLite connection pool with WAL mode
- **RedisBridge** (`core/redis_bridge.py`) — Publishes Python events to Redis for Node.js consumption

### Non-Singletons (Testable, Multi-instance)

These components are instantiated per-use and are fully testable in isolation:

- **Strategies** — Each strategy is a class instance with its own state
- **Signals** — Dataclass instances, created and discarded per cycle
- **Orders** — Value objects representing trade orders
- **Positions** — Value objects representing open trades
- **Risk calculations** — Stateless functions / classes per check
- **Broker adapters** — Swappable (MT5, mock, etc.)

## Event Schema

All events conform to a standard schema:

```python
@dataclass
class NexusEvent:
    event_id: str          # UUID
    event_type: str        # Enum-like constant
    timestamp: float       # Unix epoch
    source: str            # Component that emitted the event
    correlation_id: str    # Links related events together
    payload: dict          # Event-specific data
```

### Key Event Types

| Event | Source | Description |
|-------|--------|-------------|
| `SYSTEM_STARTED` | SystemManager | System initialization complete |
| `AGENT_STARTED` | Agent | Agent began its run loop |
| `MARKET_DATA_UPDATED` | DataManager | New OHLCV data received |
| `SIGNAL_GENERATED` | Strategy | A trading signal was produced |
| `RISK_APPROVED` | RiskEngine | Signal passed all 7 risk checks |
| `RISK_REJECTED` | RiskEngine | Signal failed a risk check |
| `ORDER_FILLED` | ExecutionEngine | Order executed on MT5 |
| `POSITION_OPENED` | PositionManager | New position tracked |
| `POSITION_CLOSED` | PositionManager | Position closed (full or partial) |
| `DRAWDOWN_WARNING` | DrawdownGuard | Drawdown approaching limit |
| `EMERGENCY_STOP` | SystemStateManager | System halted — no new trades |

## Risk Engine (Final Gatekeeper)

The Risk Engine is the **only** path from signal to execution. Every trade must pass all 7 chained checks:

```
Signal → [1] Risk per trade
           → [2] Daily loss limit
           → [3] Max drawdown
           → [4] Position count limit
           → [5] Correlation check
           → [6] Risk:Reward ratio
           → [7] Volume validation
           → RISK_APPROVED or RISK_REJECTED
```

Any single check failure produces `RISK_REJECTED`. All 7 must pass for `RISK_APPROVED`.

## Execution Safety

The `ExecutionEngine` enforces a second layer of defense. It **rejects** execution if any of these conditions are true:

1. Missing risk approval (`RISK_APPROVED` event not found)
2. Expired approval (approval TTL exceeded)
3. Invalid signal (malformed or missing fields)
4. Invalid volume (zero, negative, or below minimum)
5. Invalid SL/TP (missing, zero, or misaligned with direction)
6. Excessive exposure (would breach portfolio limits)
7. Emergency-stop state active (`EMERGENCY_STOP` event emitted)
8. MT5 unavailable (live mode requires broker connection)

This defense-in-depth ensures that even if the Risk Engine has a bug, the Execution Engine will not place dangerous trades.
