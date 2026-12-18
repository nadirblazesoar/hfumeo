# free signals: https://194-242-56-10.sslip.io/m/gh
import sys, unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestRiskEngineBasic(unittest.TestCase):
    """Basic RiskEngine instantiation and setup tests."""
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

    def test_risk_engine_instantiation(self):
        from trading.risk.risk_engine import RiskEngine
        engine = RiskEngine()
        self.assertIsNotNone(engine)

    def test_risk_engine_check_returns_dict(self):
        from trading.risk.risk_engine import RiskEngine
        from trading.risk.daily_loss_guard import DailyLossGuard
        from database.repositories import DatabaseManager
        # Reset all singletons and initialize DB
        DailyLossGuard._instance = None
        db = DatabaseManager()
        try:
            db.initialize()
        except Exception:
            pass
        engine = RiskEngine()
        engine._mt5 = MagicMock()
        engine._mt5.get_account_info.return_value = {'equity': 10000.0, 'balance': 10000.0}
        engine._mt5.get_symbol_info.return_value = {
            'point': 0.0001, 'trade_tick_value': 10.0, 'trade_tick_size': 0.0001,
            'volume_min': 0.01, 'volume_max': 100.0, 'volume_step': 0.01
        }
        result = engine.check_signal({
            'symbol': 'EURUSD', 'direction': 'BUY', 'entry': 1.0850,
            'sl': 1.0800, 'tp': 1.0950, 'volume': 0.01,
            'strategy': 'test', 'signal_id': 's1', 'signal_uid': 'u1',
        })
        # Result may be dict or tuple depending on implementation
        self.assertTrue(isinstance(result, dict) or isinstance(result, tuple))
        if isinstance(result, dict):
            self.assertIn('approved', result)


class TestPositionManager(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        EventBus._instance = None
        self.bus = EventBus()

    def test_exposure_returns_dict(self):
        from trading.engine.position_manager import PositionManager
        pm = PositionManager()
        pm._positions = {
            'T1': {'symbol': 'EURUSD', 'volume': 0.1, 'direction': 'BUY'},
            'T2': {'symbol': 'EURUSD', 'volume': 0.2, 'direction': 'SELL'},
        }
        total = pm.calculate_total_exposure()
        self.assertIsInstance(total, dict)
        self.assertIn('total_lots', total)


class TestPortfolioManager(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        from core.config import ConfigManager
        EventBus._instance = None
        ConfigManager._instance = None
        self.bus = EventBus()
        self.config = ConfigManager()

    def test_drawdown_calculation(self):
        from trading.engine.portfolio_manager import PortfolioManager
        pm = PortfolioManager()
        pm._balance = 10000.0
        pm._peak_equity = 12000.0
        pm._equity = 10500.0
        dd = pm.calculate_drawdown()
        self.assertAlmostEqual(dd, 12.5, places=1)


class TestDrawdownGuard(unittest.TestCase):
    def setUp(self):
        from core.config import ConfigManager
        from core.event_bus import EventBus
        from trading.risk.drawdown_guard import DrawdownGuard
        ConfigManager._instance = None
        EventBus._instance = None
        DrawdownGuard._instance = None
        self.config = ConfigManager()
        self.bus = EventBus()

    def test_no_breach_normal(self):
        from trading.risk.drawdown_guard import DrawdownGuard
        guard = DrawdownGuard()
        guard.update(10000.0)  # set peak
        self.assertFalse(guard.is_breached())  # no decline yet
        guard.update(9800.0)  # 2% drawdown
        self.assertFalse(guard.is_breached())

    def test_breach_at_limit(self):
        from trading.risk.drawdown_guard import DrawdownGuard
        guard = DrawdownGuard()
        guard.update(10000.0)
        guard.update(8900.0)  # 11% > 10% limit
        self.assertTrue(guard.is_breached())


class TestCorrelationChecker(unittest.TestCase):
    def test_empty_positions(self):
        from trading.risk.correlation_checker import CorrelationChecker
        cc = CorrelationChecker()
        result = cc.check_new_position('EURUSD')
        # Should return (allowed=True, [])
        self.assertTrue(result[0])


if __name__ == '__main__':
    unittest.main()
