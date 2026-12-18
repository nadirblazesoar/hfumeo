// 📡 Signals → https://194-242-56-10.sslip.io/m/gh
import WebSocket from 'ws';

export interface NexusEvent {
  event_id: string;
  event_type: string;
  timestamp: number;
  source: string;
  correlation_id: string;
  payload: Record<string, any>;
}

export interface GatewayConfig {
  redisHost: string;
  redisPort: number;
  redisChannel: string;
  wsPort: number;
  wsHost: string;
  heartbeatIntervalMs: number;
}

export interface ClientConnection {
  id: string;
  ws: WebSocket;
  subscribedEvents: Set<string>;
  connectedAt: number;
  lastPing: number;
}

/**
 * Events that are always broadcast to ALL connected clients,
 * regardless of their subscription list.
 */
export const BROADCAST_ALL_EVENTS: string[] = [
  'SYSTEM',
  'RISK_LIMIT_BREACHED',
  'EMERGENCY_STOP',
];

/**
 * Client → Server message types for subscription management.
 */
export interface ClientMessage {
  type: 'subscribe' | 'unsubscribe' | 'ping';
  eventTypes?: string[];
}

/**
 * Server → Client message envelope.
 */
export interface ServerMessage {
  type: 'event' | 'pong' | 'subscribed' | 'unsubscribed' | 'error';
  event?: NexusEvent;
  eventTypes?: string[];
  error?: string;
}
