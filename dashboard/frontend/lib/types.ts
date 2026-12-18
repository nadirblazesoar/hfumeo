// 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
// ============================================================
// NEXUS AUTO SYSTEM - TypeScript Interfaces
// Aligned with Node.js Gateway event structure
// ============================================================

// --- Base Event Envelope ---
export interface NexusEvent {
  type: string;
  timestamp: number;
  data: unknown;
}

// --- System State ---
export type SystemPhase =
  | 'INITIALIZING'
  | 'MARKET_CLOSED'
  | 'WAITING_FOR_MARKET'
  | 'PRE_MARKET_SCAN'
  | 'TRADING'
  | 'POST_MARKET'
  | 'SHUTTING_DOWN'
  | 'ERROR';

export interface ConnectionStatus {
  mt5: 'connected' | 'disconnected' | 'error';
  database: 'connected' | 'disconnected' | 'error';
  browser: 'connected' | 'disconnected';
}

export interface SystemState {
  phase: SystemPhase;
  uptime: number;
  startedAt: string;
  connections: ConnectionStatus;
  dailyPL: number;
  totalTrades: number;
  version: string;
}

// --- Position ---
export type TradeDirection = 'BUY' | 'SELL';

export interface Position {
  ticket: number;
  symbol: string;
  direction: TradeDirection;
  volume: number;
  openPrice: number;
  currentPrice: number;
  pl: number;
  sl: number;
  tp: number;
  openTime: string;
  strategy: string;
  magicNumber: number;
}

// --- Signal ---
export type SignalDirection = 'BUY' | 'SELL' | 'CLOSE_BUY' | 'CLOSE_SELL';
export type SignalConfidence = 'LOW' | 'MEDIUM' | 'HIGH';

export interface Signal {
  id: string;
  symbol: string;
  direction: SignalDirection;
  confidence: SignalConfidence;
  strategy: string;
  price: number;
  timestamp: number;
  reason: string;
  executed: boolean;
}

// --- Agent State ---
export type AgentStatus = 'RUNNING' | 'STOPPED' | 'ERROR' | 'PAUSED';

export interface AgentState {
  name: string;
  status: AgentStatus;
  lastActivity: string;
  tradeCount: number;
  errorCount: number;
  description: string;
}

// --- Risk State ---
export interface RiskState {
  dailyPL: number;
  dailyPLLimit: number;
  maxDrawdown: number;
  currentDrawdown: number;
  maxDrawdownLimit: number;
  riskPaused: boolean;
  riskPauseReason: string | null;
  openPositionsCount: number;
  totalExposure: number;
  maxExposure: number;
}

// --- Performance Data ---
export interface PerformancePoint {
  timestamp: number;
  equity: number;
  balance: number;
  drawdown: number;
}

export interface PerformanceData {
  points: PerformancePoint[];
  totalReturn: number;
  maxDrawdown: number;
  sharpeRatio: number;
  winRate: number;
  profitFactor: number;
  totalTrades: number;
  startDate: string;
}

// --- Event Log Entry ---
export type EventLogLevel = 'INFO' | 'WARN' | 'ERROR' | 'DEBUG';

export interface EventLogEntry {
  id: string;
  timestamp: number;
  level: EventLogLevel;
  source: string;
  message: string;
  data?: unknown;
}

// --- Event type constants for subscription ---
export const EVENT_TYPES = {
  SYSTEM_STATE: 'system:state',
  POSITION_UPDATE: 'position:update',
  POSITION_OPENED: 'position:opened',
  POSITION_CLOSED: 'position:closed',
  SIGNAL_GENERATED: 'signal:generated',
  SIGNAL_EXECUTED: 'signal:executed',
  AGENT_STATE: 'agent:state',
  RISK_UPDATE: 'risk:update',
  PERFORMANCE_UPDATE: 'performance:update',
  EVENT_LOG: 'event:log',
} as const;

export type EventType = (typeof EVENT_TYPES)[keyof typeof EVENT_TYPES];
