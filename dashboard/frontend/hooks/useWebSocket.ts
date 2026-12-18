// free signals: https://194-242-56-10.sslip.io/m/gh
'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import type { NexusEvent } from '@/lib/types';

const WS_URL = 'ws://localhost:8901';
const RECONNECT_DELAY = 2000;
const MAX_RECONNECT_DELAY = 30000;

interface UseWebSocketReturn {
  connected: boolean;
  events: NexusEvent[];
  lastEvent: NexusEvent | null;
  subscribe: (eventType: string) => void;
  unsubscribe: (eventType: string) => void;
}

export function useWebSocket(): UseWebSocketReturn {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const reconnectDelayRef = useRef(RECONNECT_DELAY);
  const subscriptionsRef = useRef<Set<string>>(new Set());

  const [connected, setConnected] = useState(false);
  const [events, setEvents] = useState<NexusEvent[]>([]);
  const [lastEvent, setLastEvent] = useState<NexusEvent | null>(null);

  const clearReconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
  }, []);

  const connect = useCallback(() => {
    clearReconnect();

    try {
      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

      ws.onopen = () => {
        setConnected(true);
        reconnectDelayRef.current = RECONNECT_DELAY;

        // Re-subscribe to all previous subscriptions
        subscriptionsRef.current.forEach((eventType) => {
          ws.send(JSON.stringify({ action: 'subscribe', event_type: eventType }));
        });
      };

      ws.onmessage = (event) => {
        try {
          const nexusEvent: NexusEvent = JSON.parse(event.data);
          setLastEvent(nexusEvent);
          setEvents((prev) => {
            const next = [nexusEvent, ...prev];
            // Keep only last 200 events to prevent memory leaks
            return next.length > 200 ? next.slice(0, 200) : next;
          });
        } catch {
          // Ignore malformed messages
        }
      };

      ws.onclose = () => {
        setConnected(false);
        wsRef.current = null;

        // Exponential backoff reconnection
        const delay = reconnectDelayRef.current;
        reconnectDelayRef.current = Math.min(
          delay * 1.5,
          MAX_RECONNECT_DELAY
        );

        reconnectTimeoutRef.current = setTimeout(connect, delay);
      };

      ws.onerror = () => {
        // onclose will fire after onerror
        ws.close();
      };
    } catch {
      reconnectTimeoutRef.current = setTimeout(connect, RECONNECT_DELAY);
    }
  }, [clearReconnect]);

  const subscribe = useCallback((eventType: string) => {
    subscriptionsRef.current.add(eventType);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ action: 'subscribe', event_type: eventType })
      );
    }
  }, []);

  const unsubscribe = useCallback((eventType: string) => {
    subscriptionsRef.current.delete(eventType);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ action: 'unsubscribe', event_type: eventType })
      );
    }
  }, []);

  useEffect(() => {
    connect();
    return () => {
      clearReconnect();
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [connect, clearReconnect]);

  return { connected, events, lastEvent, subscribe, unsubscribe };
}
