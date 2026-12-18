// 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
'client';

import { useState, useEffect, useMemo } from 'react';
import { useWebSocket } from './useWebSocket';
import {
  EVENT_TYPES,
  type NexusEvent,
  type SystemState,
  type Position,
  type Signal,
  type AgentState,
  type RiskState,
  type PerformanceData,
  type EventLogEntry,
} from '@/lib/types';

// --- Mock Data for when WebSocket is not connected ---

const MOCK_SYSTEM_STATE: SystemState = {
  phase: 'WAITING_FOR_MARKET',
  uptime: 0,
  startedAt: new Date().toISOString(),
  connections: {
    mt5: 'disconnected',
    database: 'disconnected',
    browser: 'connected',
  },
  dailyPL: 0,
  totalTrades: 0,
  version: '1.0.0',
};

const MOCK_RISK_STATE: RiskState = {
  dailyPL: 0,
  dailyPLLimit: -500,
  maxDrawdown: 0,
  currentDrawdown: 0,
  maxDrawdownLimit: -1000,
  riskPaused: false,
  riskPauseReason: null,
  openPositionsCount: 0,
  totalExposure: 0,
  maxExposure: 5000,
};

const MOCK_PERFORMANCE: PerformanceData = {
  points: [],
  totalReturn: 0,
  maxDrawdown: 0,
  sharpeRatio: 0,
  winRate: 0,
  profitFactor: 0,
  totalTrades: 0,
  startDate: new Date().toISOString().split('T')[0],
};

const MOCK_AGENTS: AgentState[] = [
  {
    name: 'Market Scanner',
    status: 'STOPPED',
    lastActivity: '—',
    tradeCount: 0,
    errorCount: 0,
    description: 'Scans market for trading opportunities',
  },
  {
    name: 'Risk Manager',
    status: 'STOPPED',
    lastActivity: '—',
    tradeCount: 0,
    errorCount: 0,
    description: 'Manages risk parameters and limits',
  },
  {
    name: 'Signal Generator',
    status: 'STOPPED',
    lastActivity: '—',
    tradeCount: 0,
    errorCount: 0,
    description: 'Generates trading signals from analysis',
  },
  {
    name: 'Trade Executor',
    status: 'STOPPED',
    lastActivity: '—',
    tradeCount: 0,
    errorCount: 0,
    description: 'Executes trades on MT5',
  },
  {
    name: 'Position Monitor',
    status: 'STOPPED',
    lastActivity: '—',
    tradeCount: 0,
    errorCount: 0,
    description: 'Monitors open positions and P/L',
  },
];

const MOCK_SIGNALS: Signal[] = [
  {
    id: 'demo-1',
    symbol: 'EURUSD',
    direction: 'BUY',
    confidence: 'HIGH',
    strategy: 'Trend Following',
    price: 1.0852,
    timestamp: Date.now() - 120000,
    reason: 'Strong bullish momentum on H4 with RSI divergence reversal',
    executed: false,
  },
  {
    id: 'demo-2',
    symbol: 'GBPUSD',
    direction: 'SELL',
    confidence: 'MEDIUM',
    strategy: 'Mean Reversion',
    price: 1.2634,
    timestamp: Date.now() - 300000,
    reason: 'Price at upper Bollinger Band with overbought RSI',
    executed: false,
  },
  {
    id: 'demo-3',
    symbol: 'USDJPY',
    direction: 'BUY',
    confidence: 'LOW',
    strategy: 'Breakout',
    price: 149.82,
    timestamp: Date.now() - 600000,
    reason: 'Approaching key resistance level with volume increase',
    executed: false,
  },
];

const MOCK_POSITIONS: Position[] = [
  {
    ticket: 100001,
    symbol: 'EURUSD',
    direction: 'BUY',
    volume: 0.1,
    openPrice: 1.0845,
    currentPrice: 1.0862,
    pl: 17.0,
    sl: 1.0825,
    tp: 1.0900,
    openTime: new Date(Date.now() - 3600000).toISOString(),
    strategy: 'Trend Following',
    magicNumber: 100001,
  },
  {
    ticket: 100002,
    symbol: 'GBPUSD',
    direction: 'SELL',
    volume: 0.08,
    openPrice: 1.2650,
    currentPrice: 1.2643,
    pl: 5.6,
    sl: 1.2680,
    tp: 1.2590,
    openTime: new Date(Date.now() - 1800000).toISOString(),
    strategy: 'Mean Reversion',
    magicNumber: 100002,
  },
  {
    ticket: 100003,
    symbol: 'USDJPY',
    direction: 'BUY',
    volume: 0.12,
    openPrice: 149.75,
    currentPrice: 149.60,
    pl: -18.0,
    sl: 149.50,
    tp: 150.20,
    openTime: new Date(Date.now() - 2400000).toISOString(),
    strategy: 'Breakout',
    magicNumber: 100003,
  },
];

const MOCK_EVENTS: EventLogEntry[] = [
  {
    id: 'evt-1',
    timestamp: Date.now() - 60000,
    level: 'INFO',
    source: 'System',
    message: 'Dashboard initialized - waiting for WebSocket connection',
  },
  {
    id: 'evt-2',
    timestamp: Date.now() - 120000,
    level: 'WARN',
    source: 'Market Scanner',
    message: 'Market currently closed - next session opens at 08:00',
  },
  {
    id: 'evt-3',
    timestamp: Date.now() - 180000,
    level: 'DEBUG',
    source: 'Risk Manager',
    message: 'Daily risk limits initialized: max loss -$500, max drawdown -$1000',
  },
];

// --- Event type to subscription mapping ---

const SUBSCRIPTIONS: string[] = [
  EVENT_TYPES.SYSTEM_STATE,
  EVENT_TYPES.POSITION_UPDATE,
  EVENT_TYPES.POSITION_OPENED,
  EVENT_TYPES.POSITION_CLOSED,
  EVENT_TYPES.SIGNAL_GENERATED,
  EVENT_TYPES.SIGNAL_EXECUTED,
  EVENT_TYPES.AGENT_STATE,
  EVENT_TYPES.RISK_UPDATE,
  EVENT_TYPES.PERFORMANCE_UPDATE,
  EVENT_TYPES.EVENT_LOG,
];

// --- Hook ---

interface UseNexusEventsReturn {
  connected: boolean;
  systemState: SystemState;
  positions: Position[];
  signals: Signal[];
  agents: AgentState[];
  riskState: RiskState;
  performanceData: PerformanceData;
  eventLog: EventLogEntry[];
}

export function useNexusEvents(): UseNexusEventsReturn {
  const { connected, events, subscribe } = useWebSocket();

  // Auto-subscribe to all event types
  useEffect(() => {
    SUBSCRIPTIONS.forEach((et) => subscribe(et));
  }, [subscribe]);

  // State from real-time events
  const [systemState, setSystemState] = useState<SystemState>(MOCK_SYSTEM_STATE);
  const [positions, setPositions] = useState<Position[]>(MOCK_POSITIONS);
  const [signals, setSignals] = useState<Signal[]>(MOCK_SIGNALS);
  const [agents, setAgents] = useState<AgentState[]>(MOCK_AGENTS);
  const [riskState, setRiskState] = useState<RiskState>(MOCK_RISK_STATE);
  const [performanceData, setPerformanceData] = useState<PerformanceData>(MOCK_PERFORMANCE);
  const [eventLog, setEventLog] = useState<EventLogEntry[]>(MOCK_EVENTS);

  // Process incoming events
  useEffect(() => {
    if (events.length === 0) return;

    const latest = events[0];
    const { type, data } = latest;

    switch (type) {
      case EVENT_TYPES.SYSTEM_STATE:
        setSystemState(data as SystemState);
        break;

      case EVENT_TYPES.POSITION_UPDATE:
      case EVENT_TYPES.POSITION_OPENED:
        setPositions((prev) => {
          const updated = data as Position;
          const idx = prev.findIndex((p) => p.ticket === updated.ticket);
          if (idx >= 0) {
            const next = [...prev];
            next[idx] = updated;
            return next;
          }
          return [updated, ...prev];
        });
        break;

      case EVENT_TYPES.POSITION_CLOSED: {
        const closed = data as Position;
        setPositions((prev) => prev.filter((p) => p.ticket !== closed.ticket));
        break;
      }

      case EVENT_TYPES.SIGNAL_GENERATED:
      case EVENT_TYPES.SIGNAL_EXECUTED:
        setSignals((prev) => {
          const signal = data as Signal;
          const idx = prev.findIndex((s) => s.id === signal.id);
          if (idx >= 0) {
            const next = [...prev];
            next[idx] = signal;
            return next;
          }
          return [signal, ...prev].slice(0, 50);
        });
        break;

      case EVENT_TYPES.AGENT_STATE:
        setAgents((prev) => {
          const updated = data as AgentState;
          const idx = prev.findIndex((a) => a.name === updated.name);
          if (idx >= 0) {
            const next = [...prev];
            next[idx] = updated;
            return next;
          }
          return [updated, ...prev];
        });
        break;

      case EVENT_TYPES.RISK_UPDATE:
        setRiskState(data as RiskState);
        break;

      case EVENT_TYPES.PERFORMANCE_UPDATE:
        setPerformanceData(data as PerformanceData);
        break;

      case EVENT_TYPES.EVENT_LOG:
        setEventLog((prev) => {
          const entry = data as EventLogEntry;
          return [entry, ...prev].slice(0, 100);
        });
        break;
    }
  }, [events]);

  // When connection status changes, reset to mocks if disconnected
  const isConnected = connected;

  return useMemo(
    () => ({
      connected: isConnected,
      systemState,
      positions,
      signals,
      agents,
      riskState,
      performanceData,
      eventLog,
    }),
    [isConnected, systemState, positions, signals, agents, riskState, performanceData, eventLog]
  );
}
