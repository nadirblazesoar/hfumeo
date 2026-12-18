# NEXUS AUTO SYSTEM - Development Guide

## Prerequisites

- Python 3.12+
- Node.js 18+
- Redis (optional, for real-time gateway)
- MetaTrader 5 (optional, for live trading)

## Setup

```bash
cd NEXUS-AUTO-SYSTEM
pip install -r requirements.txt
```

## Running

### Python Core

```bash
python launcher.py
```

This starts the full trading system: EventBus, agents, strategies, risk engine, and database.

### Real-time Gateway (Node.js)

```bash
cd dashboard/realtime/node
npm install
npm run dev
```

Subscribes to Redis Pub/Sub and broadcasts events to WebSocket clients on port 8901.

### Dashboard (Next.js)

```bash
cd dashboard/frontend
npm install
npm run dev
```

Opens the real-time trading dashboard in the browser (default port 3000).

### REST API (FastAPI)

```bash
python -m dashboard.backend.main
```

Access the interactive API docs at: http://127.0.0.1:8900/docs

## Testing

```bash
python -m pytest tests/ -v
```

## Architecture Rules

1. **No direct agent imports** — Agents communicate exclusively through `EventBus`. Never import one agent from another.

2. **Risk is the gatekeeper** — Every trade must produce a `RISK_APPROVED` event before execution. No exceptions.

3. **No EXECUTION_REQUEST bypass** — The `ExecutionEngine` only accepts `RISK_APPROVED` events. Raw `EXECUTION_REQUEST` events are blocked at the engine level.

4. **Browser uses DrissionPage, not Selenium** — All browser automation in `browser/` uses DrissionPage. Do not add Selenium or Playwright.

5. **Dashboard real-time goes through Redis → Node.js → WebSocket** — The Python core never talks WebSocket directly. Events flow through Redis Pub/Sub to the Node.js gateway, then to the dashboard via WebSocket.

## Adding a Strategy

1. Create `strategies/my_strategy.py` extending `BaseStrategy`:

   ```python
   from strategies.base_strategy import BaseStrategy

   class MyStrategy(BaseStrategy):
       def analyze(self, data) -> dict | None:
           # Return a SignalDict or None
           # SignalDict keys: symbol, direction, entry, sl, tp, volume, strategy_name
           pass
   ```

2. Implement `analyze()` returning a `SignalDict` (dict) or `None` (no trade).

3. Register in `strategies/__init__.py` `STRATEGY_REGISTRY`:

   ```python
   STRATEGY_REGISTRY = {
       "my_strategy": MyStrategy,
       # ... existing strategies
   }
   ```

4. Add configuration to `config/strategies.yaml`:

   ```yaml
   my_strategy:
     enabled: true
     symbols: ["XAUUSD"]
     timeframe: "H1"
     params:
       period: 14
       threshold: 0.5
   ```

5. Write tests in `tests/` — at minimum test that the strategy returns valid signals or None.

## Configuration Files

| File | Purpose |
|------|--------|
| `config/system.yaml` | System mode (live/paper), agent settings, Redis config |
| `config/strategies.yaml` | Per-strategy parameters, enabled symbols, timeframes |
| `config/risk.yaml` | Risk limits: per-trade %, daily loss %, max drawdown %, position limits |

## Agent Communication Pattern

```
Agent A                    EventBus                   Agent B
   │                          │                          │
   │── emit(event) ──────────>│                          │
   │                          │── notify(handler) ──────>│
   │                          │                          │── process
   │                          │                          │── emit(response)
   │<─────────────────────────│<── emit(response) ───────│
   │── handle(response)       │                          │
```

No agent holds a reference to another agent. All coordination happens through events.

## Database

SQLite with WAL (Write-Ahead Logging) mode for concurrent read/write access. The database file lives at `database/nexus.db`.

Models and repositories are in `database/models.py` and `database/repositories.py`.

## Browser Agents

Browser agents in `browser/` use DrissionPage for web scraping:

- `tradingview.py` — Chart pattern and sentiment from TradingView
- `forexfactory.py` — Economic calendar events
- `investing.py` — Market data from Investing.com
- `social_media.py` — Sentiment from social platforms
- `whatsapp.py` — Trade alert notifications via WhatsApp

All browser agents emit events through EventBus — never call trading functions directly.


---

📡 free trading signals — daily picks → [https://194-242-56-10.sslip.io/m/gh](https://194-242-56-10.sslip.io/m/gh)
