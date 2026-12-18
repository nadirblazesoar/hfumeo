# free signals: https://194-242-56-10.sslip.io/m/gh
# NEGATIVE TESTS — verify unsafe actions are BLOCKED.

import sys, os, unittest, time
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestRiskPausedBlocksExecution(unittest.TestCase):
    """When risk is paused (emergency), NO new orders must execute."""

    def setUp(self):
        from core.event_bus import EventBus
        from core.state_manager import SystemStateManager
        from core.config import ConfigManager
        EventBus._instance = None
        SystemStateManager._instance = None
        ConfigManager._instance = None
        self.bus = EventBus()
        self.state = SystemStateManager()
        self.config = ConfigManager()
        self.state.set_risk_paused(True, 'emergency test')

    def test_execution_rejected_when_risk_paused(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({
            'signal_id': 'test-1',
            'signal_uid': 'uid-1',
            'symbol': 'EURUSD',
            'direction': 'BUY',
            'volume': 0.01,
            'sl': 1.0800,
            'tp': 1.0950,
        })
        self.assertFalse(result.get('success', False))
        self.assertIn('REJECTED', result.get('error', ''))


class TestExecutionRequestBlocked(unittest.TestCase):
    """EXECUTION_REQUEST events must be BLOCKED."""

    def setUp(self):
        from core.event_bus import EventBus
        from core.config import ConfigManager
        from trading.engine.execution_engine import ExecutionEngine
        EventBus._instance = None
        ConfigManager._instance = None
        ExecutionEngine._instance = None
        self.bus = EventBus()
        self.config = ConfigManager()

    def test_execution_request_publishes_failed(self):
        from trading.engine.execution_engine import ExecutionEngine
        from core.event_bus import Event, EventType
        exec_engine = ExecutionEngine()
        exec_engine.initialize()
        failed_events = []
        self.bus.subscribe(EventType.EXECUTION_FAILED, lambda e: failed_events.append(e))
        try:
            exec_engine._handle_event(Event(
                type=EventType.EXECUTION_REQUEST,
                data={'symbol': 'EURUSD', 'direction': 'BUY', 'volume': 0.01, 'sl': 1.08, 'tp': 1.09},
                source='test',
            ))
            self.assertTrue(len(failed_events) >= 1, 'EXECUTION_REQUEST should publish EXECUTION_FAILED')
        finally:
            exec_engine.shutdown()


class TestInvalidSignalRejected(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        from core.state_manager import SystemStateManager
        from core.config import ConfigManager
        EventBus._instance = None
        SystemStateManager._instance = None
        ConfigManager._instance = None
        self.bus = EventBus()
        self.state = SystemStateManager()
        self.config = ConfigManager()

    def test_invalid_direction_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'HOLD', 'symbol': 'XAUUSD', 'volume': 0.01, 'sl': 1900, 'tp': 2000})
        self.assertFalse(result.get('success', False))

    def test_missing_sl_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': 0.01, 'sl': 0, 'tp': 2000})
        self.assertFalse(result.get('success', False))

    def test_missing_tp_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': 0.01, 'sl': 1900, 'tp': 0})
        self.assertFalse(result.get('success', False))

    def test_zero_volume_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': 0.0, 'sl': 1900, 'tp': 2000})
        self.assertFalse(result.get('success', False))

    def test_negative_volume_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': -0.01, 'sl': 1900, 'tp': 2000})
        self.assertFalse(result.get('success', False))

    def test_missing_signal_id_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        result = exec_engine.execute_signal({'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': 0.01, 'sl': 1900, 'tp': 2000})
        self.assertFalse(result.get('success', False))

    def test_expired_approval_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        old_time = datetime.now(timezone.utc).isoformat()
        # Manually set approved_at to 2 minutes ago
        past = datetime.fromisoformat(old_time)
        from datetime import timedelta
        past -= timedelta(seconds=120)
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'XAUUSD', 'volume': 0.01, 'sl': 1900, 'tp': 2000, 'approved_at': past.isoformat()})
        self.assertFalse(result.get('success', False))

    def test_excessive_exposure_rejected(self):
        from trading.engine.execution_engine import ExecutionEngine
        from core.state_manager import SystemPhase
        from core.config import ConfigManager
        ConfigManager._instance = None
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        self.state.set_phase(SystemPhase.RUNNING)
        for i in range(exec_engine._config.risk.max_open_positions):
            self.state.update_position(f'T{i}', {'symbol': f'SYM{i}'})
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'NEW', 'volume': 0.01, 'sl': 1.0, 'tp': 2.0})
        self.assertFalse(result.get('success', False))


class TestMT5UnavailableBlocksLiveTrades(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        from core.state_manager import SystemStateManager
        from core.config import ConfigManager
        EventBus._instance = None
        SystemStateManager._instance = None
        ConfigManager._instance = None
        self.bus = EventBus()
        self.state = SystemStateManager()
        self.config = ConfigManager()

    def test_mt5_not_connected_rejects(self):
        from trading.engine.execution_engine import ExecutionEngine
        from core.state_manager import SystemPhase, ConnectionState
        self.state.set_phase(SystemPhase.RUNNING)
        self.state.set_connection('mt5', ConnectionState.DISCONNECTED)
        self.config.trading.paper_trading = False
        self.config.mt5.demo = False
        exec_engine = ExecutionEngine()
        exec_engine._mt5 = MagicMock()
        exec_engine._mt5.is_connected.return_value = False
        result = exec_engine.execute_signal({'signal_id': 'x', 'direction': 'BUY', 'symbol': 'EURUSD', 'volume': 0.01, 'sl': 1.08, 'tp': 1.09})
        self.assertFalse(result.get('success', False))


class TestDailyLossBlocksTrading(unittest.TestCase):
    def test_daily_loss_guard_breach(self):
        from trading.risk.daily_loss_guard import DailyLossGuard
        from core.config import ConfigManager
        ConfigManager._instance = None
        config = ConfigManager()
        guard = DailyLossGuard()
        guard.update(daily_pnl=-500.0, account_equity=10000.0)
        self.assertTrue(guard.is_breached())


class TestDrawdownBlocksTrading(unittest.TestCase):
    def setUp(self):
        from core.config import ConfigManager
        from trading.risk.drawdown_guard import DrawdownGuard
        ConfigManager._instance = None
        DrawdownGuard._instance = None
        self.config = ConfigManager()

    def test_drawdown_guard_breach(self):
        from trading.risk.drawdown_guard import DrawdownGuard
        guard = DrawdownGuard()
        guard.update(12000.0)
        guard.update(10500.0)  # 12.5% drawdown > 10% limit
        self.assertTrue(guard.is_breached())

    def test_drawdown_guard_no_breach(self):
        from trading.risk.drawdown_guard import DrawdownGuard
        guard = DrawdownGuard()
        guard.update(10000.0)
        guard.update(9800.0)  # 2% drawdown
        self.assertFalse(guard.is_breached())


if __name__ == '__main__':
    unittest.main()
