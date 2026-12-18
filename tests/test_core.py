import sys, os, unittest, tempfile, time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestConfigManager(unittest.TestCase):
    def setUp(self):
        from core.config import ConfigManager
        ConfigManager._instance = None
        self.config = ConfigManager()

    def test_load_creates_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.config.load(tmpdir)
            self.assertTrue(os.path.exists(Path(tmpdir)))

    def test_default_values(self):
        self.assertFalse(self.config.trading.live_trading)
        self.assertTrue(self.config.trading.paper_trading)
        self.assertEqual(self.config.risk.max_drawdown_pct, 10.0)

    def test_to_dict(self):
        d = self.config.to_dict()
        self.assertIn('mt5', d)
        self.assertIn('risk', d)
        self.assertIn('trading', d)

    def test_summary(self):
        s = self.config.summary()
        self.assertIn('NEXUS', s)


class TestEventBus(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        EventBus._instance = None
        self.bus = EventBus()

    def test_subscribe_and_publish(self):
        from core.event_bus import Event, EventType
        received = []

        def handler(event):
            received.append(event)

        self.bus.subscribe(EventType.SIGNAL_GENERATED, handler)
        self.bus.publish_simple(EventType.SIGNAL_GENERATED, {'symbol': 'EURUSD'})
        self.assertEqual(len(received), 1)

    def test_unsubscribe(self):
        from core.event_bus import Event, EventType
        received = []

        def handler(event):
            received.append(event)

        self.bus.subscribe(EventType.SIGNAL_GENERATED, handler)
        self.bus.unsubscribe(EventType.SIGNAL_GENERATED, handler)
        self.bus.publish_simple(EventType.SIGNAL_GENERATED, {})
        self.assertEqual(len(received), 0)

    def test_stats(self):
        from core.event_bus import EventType
        self.bus.publish_simple(EventType.SYSTEM_HEARTBEAT, {})
        stats = self.bus.get_stats()
        self.assertEqual(stats['published'], 1)

    def test_clear(self):
        from core.event_bus import EventType
        self.bus.publish_simple(EventType.SYSTEM_HEARTBEAT, {})
        self.bus.clear()
        stats = self.bus.get_stats()
        self.assertEqual(stats['published'], 0)


class TestSystemStateManager(unittest.TestCase):
    def setUp(self):
        from core.event_bus import EventBus
        from core.state_manager import SystemStateManager
        EventBus._instance = None
        SystemStateManager._instance = None
        self.state = SystemStateManager()

    def test_phase_transitions(self):
        from core.state_manager import SystemPhase
        self.state.set_phase(SystemPhase.RUNNING)
        self.assertEqual(self.state.phase, SystemPhase.RUNNING)

    def test_agent_states(self):
        from core.state_manager import AgentState
        self.state.set_agent_state('test_agent', AgentState.RUNNING)
        self.assertEqual(self.state.get_agent_state('test_agent'), AgentState.RUNNING)

    def test_risk_pause(self):
        self.state.set_risk_paused(True, 'test')
        self.assertTrue(self.state.risk_paused)

    def test_positions(self):
        self.state.update_position('T1', {'symbol': 'EURUSD', 'pnl': 10.0})
        self.assertEqual(self.state.open_position_count, 1)

    def test_snapshot(self):
        snap = self.state.get_snapshot()
        self.assertIn('phase', snap)
        self.assertIn('agents', snap)
        self.assertIn('risk_paused', snap)

    def test_reset(self):
        self.state.set_risk_paused(True)
        self.state.update_position('T1', {})
        self.state.reset()
        self.assertFalse(self.state.risk_paused)
        self.assertEqual(self.state.open_position_count, 0)


class TestEventSchema(unittest.TestCase):
    def test_create(self):
        from core.event_schema import EventSchema
        evt = EventSchema.create('signal.generated', 'strategy', {'symbol': 'XAUUSD'})
        self.assertEqual(evt.event_type, 'signal.generated')
        self.assertTrue(len(evt.event_id) > 0)

    def test_validate_valid(self):
        from core.event_schema import EventSchema
        evt = EventSchema.create(
            'signal.generated', 'strategy',
            {'symbol': 'XAUUSD', 'direction': 'BUY', 'strategy': 'smc', 'confidence': 0.8}
        )
        errors = evt.validate()
        self.assertEqual(len(errors), 0)

    def test_validate_missing_source(self):
        from core.event_schema import EventSchema
        evt = EventSchema(event_type='test', source='')
        errors = evt.validate()
        self.assertTrue(len(errors) > 0)

    def test_to_dict_roundtrip(self):
        from core.event_schema import EventSchema
        evt = EventSchema.create('test', 'src', {'key': 'val'}, correlation_id='corr-123')
        d = evt.to_dict()
        restored = EventSchema.from_dict(d)
        self.assertEqual(restored.event_id, evt.event_id)
        self.assertEqual(restored.correlation_id, 'corr-123')


if __name__ == '__main__':
    unittest.main()
