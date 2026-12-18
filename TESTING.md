# NEXUS AUTO SYSTEM - Testing Guide

## Test Structure

```
tests/
├── test_core.py            # 18 tests - Config, EventBus, StateManager, EventSchema
├── test_negative.py         # 13 tests - All rejection/blocking paths
├── test_trading.py          #  8 tests - Risk, Execution, Position, Portfolio, Guards
└── backtest_strategies.py   # Strategy backtest with simulated data
```

## Running Tests

```bash
python -m pytest tests/ -v
```

### Run a Specific File

```bash
python -m pytest tests/test_negative.py -v
```

### Run by Test Name

```bash
python -m pytest tests/ -k "risk_paused" -v
```

## Negative Tests (CRITICAL)

These tests prove that unsafe actions are **blocked** by the system. They are the most important tests in the suite because they verify the safety guarantees of the architecture.

| # | Test | What It Proves |
|---|------|---------------|
| 1 | Risk paused → execution REJECTED | No trades when risk engine is paused |
| 2 | EXECUTION_REQUEST → BLOCKED | Direct bypass of risk engine is impossible |
| 3 | Invalid direction → REJECTED | Only BUY/SELL directions are accepted |
| 4 | Missing/zero SL → REJECTED | Stop-loss is mandatory and must be valid |
| 5 | Missing/zero TP → REJECTED | Take-profit is mandatory and must be valid |
| 6 | Zero/negative volume → REJECTED | Volume must be positive and above minimum |
| 7 | Missing signal_id → REJECTED | Every execution must reference a valid signal |
| 8 | Expired approval → REJECTED | Risk approvals have a TTL and expire |
| 9 | Excessive exposure → REJECTED | Portfolio-level limits are enforced |
| 10 | MT5 unavailable (live mode) → REJECTED | Live trading requires broker connection |
| 11 | Daily loss exceeded → breach | Daily loss guard fires correctly |
| 12 | Max drawdown exceeded → breach | Drawdown guard fires correctly |

### Why Negative Tests Matter

Positive tests prove the system works when everything is correct. Negative tests prove the system **fails safely** when inputs are wrong, malicious, or edge-case. In a trading system, the negative tests are the difference between a controlled rejection and an uncontrolled loss.

## Test Coverage by Module

### test_core.py (18 tests)

- **ConfigManager**: YAML loading, defaults, overrides
- **EventBus**: Subscribe, emit, unsubscribe, event ordering
- **SystemStateManager**: State transitions, mode switching, health tracking
- **EventSchema**: Required fields, type validation, UUID generation, timestamp presence

### test_trading.py (8 tests)

- **RiskEngine**: Full 7-check chain approval, single-check rejection
- **ExecutionEngine**: Happy path with valid RISK_APPROVED event
- **PositionManager**: Open, update, close position lifecycle
- **PortfolioManager**: Exposure calculation, position aggregation
- **DailyLossGuard**: Threshold detection, breach event emission
- **DrawdownGuard**: Peak tracking, drawdown calculation, breach event

### test_negative.py (13 tests)

All 12 rejection paths listed above, plus additional edge-case coverage.

### backtest_strategies.py

- Generates simulated OHLCV data
- Runs each registered strategy against the data
- Reports signal count, win rate, and basic performance metrics
- Does **not** require MT5 or network access

## Current Test Results

```
Total tests: 39
Passed: 39
Failed: 0
Python files checked: 72
Syntax errors: 0
```

## Writing New Tests

### Test a Strategy

```python
import pytest
from strategies.my_strategy import MyStrategy

def test_my_strategy_returns_signal_on_condition():
    strategy = MyStrategy(config={"period": 14})
    data = generate_test_data(...)  # Your test OHLCV data
    signal = strategy.analyze(data)
    assert signal is not None
    assert signal["direction"] in ("BUY", "SELL")
    assert signal["sl"] > 0
    assert signal["tp"] > 0
    assert signal["volume"] > 0
```

### Test a Rejection Path

```python
def test_execution_rejects_missing_sl():
    engine = ExecutionEngine(event_bus, mock_broker)
    signal = make_signal(sl=0)  # Invalid SL
    with pytest.raises(ExecutionRejected):
        engine.execute(signal)
```

### Test a Risk Guard

```python
def test_daily_loss_guard_breaches():
    guard = DailyLossGuard(limit_pct=2.0)
    guard.record_loss(pct=1.5)
    assert not guard.is_breached()
    guard.record_loss(pct=0.6)
    assert guard.is_breached()
```

## Test Principles

1. **No MT5 dependency** — All tests run without a broker connection. Use mocks.
2. **No network dependency** — No Redis, no external APIs. Pure unit tests.
3. **No file dependency** — Config is loaded from dicts or temp files in tests.
4. **Isolation** — Each test is independent. No shared mutable state between tests.
5. **Safety first** — Every rejection path in the execution engine must have a corresponding negative test.


---

📡 free trading signals — daily picks → [https://194-242-56-10.sslip.io/m/gh](https://194-242-56-10.sslip.io/m/gh)
