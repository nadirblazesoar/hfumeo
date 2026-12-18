// free signals: https://194-242-56-10.sslip.io/m/gh
import WebSocket, { WebSocketServer as WSLibServer } from 'ws';
import { randomUUID } from 'crypto';
import {
  ClientConnection,
  ClientMessage,
  NexusEvent,
  ServerMessage,
} from './types';

export class NexusWebSocketServer {
  private wss: WSLibServer | null = null;
  private clients = new Map<string, ClientConnection>();
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private heartbeatIntervalMs: number;

  constructor(heartbeatIntervalMs: number = 30000) {
    this.heartbeatIntervalMs = heartbeatIntervalMs;
  }

  /**
   * Start the WebSocket server on the given host and port.
   */
  start(port: number, host: string = '0.0.0.0'): Promise<void> {
    return new Promise((resolve, reject) => {
      try {
        this.wss = new WSLibServer({ host, port });

        this.wss.on('listening', () => {
          console.log(`[WS] WebSocket server listening on ${host}:${port}`);
          this.startHeartbeat();
          resolve();
        });

        this.wss.on('error', (err) => {
          console.error(`[WS] Server error: ${err.message}`);
          reject(err);
        });

        this.wss.on('connection', (ws: WebSocket) => {
          this.handleConnection(ws);
        });
      } catch (err: any) {
        reject(err);
      }
    });
  }

  /**
   * Stop the WebSocket server and close all client connections.
   */
  async stop(): Promise<void> {
    this.stopHeartbeat();

    // Close all client connections
    for (const [id, conn] of this.clients) {
      this.closeConnection(id, conn);
    }
    this.clients.clear();

    if (this.wss) {
      await new Promise<void>((resolve) => {
        this.wss!.close(() => resolve());
      });
      this.wss = null;
      console.log('[WS] Server stopped');
    }
  }

  /**
   * Broadcast a NexusEvent to ALL connected clients.
   */
  broadcast(event: NexusEvent): void {
    const message: ServerMessage = { type: 'event', event };
    const data = JSON.stringify(message);

    let sent = 0;
    for (const [id, conn] of this.clients) {
      if (conn.ws.readyState === WebSocket.OPEN) {
        try {
          conn.ws.send(data);
          sent++;
        } catch (err: any) {
          console.warn(`[WS] Failed to send to client ${id}: ${err.message}`);
          this.closeConnection(id, conn);
        }
      }
    }
  }

  /**
   * Broadcast a NexusEvent only to clients subscribed to the given eventType.
   */
  broadcastToSubscribers(eventType: string, event: NexusEvent): void {
    const message: ServerMessage = { type: 'event', event };
    const data = JSON.stringify(message);

    let sent = 0;
    for (const [id, conn] of this.clients) {
      if (conn.ws.readyState === WebSocket.OPEN && conn.subscribedEvents.has(eventType)) {
        try {
          conn.ws.send(data);
          sent++;
        } catch (err: any) {
          console.warn(`[WS] Failed to send to client ${id}: ${err.message}`);
          this.closeConnection(id, conn);
        }
      }
    }
  }

  /**
   * Returns the current number of connected clients.
   */
  getClientCount(): number {
    return this.clients.size;
  }

  // ------------------------------------------------------------------
  // Private helpers
  // ------------------------------------------------------------------

  private handleConnection(ws: WebSocket): void {
    const id = randomUUID();
    const conn: ClientConnection = {
      id,
      ws,
      subscribedEvents: new Set(),
      connectedAt: Date.now(),
      lastPing: Date.now(),
    };

    this.clients.set(id, conn);
    console.log(`[WS] Client connected: ${id} (total: ${this.clients.size})`);

    ws.on('message', (raw: WebSocket.Data) => {
      this.handleMessage(id, conn, raw);
    });

    ws.on('close', (code: number, reason: Buffer) => {
      console.log(
        `[WS] Client disconnected: ${id} (code: ${code}, reason: ${reason.toString()})`
      );
      this.clients.delete(id);
    });

    ws.on('error', (err: Error) => {
      console.error(`[WS] Client ${id} error: ${err.message}`);
      this.closeConnection(id, conn);
    });

    ws.on('pong', () => {
      conn.lastPing = Date.now();
    });
  }

  private handleMessage(clientId: string, conn: ClientConnection, raw: WebSocket.Data): void {
    let parsed: ClientMessage;

    try {
      parsed = JSON.parse(raw.toString()) as ClientMessage;
    } catch {
      this.sendTo(conn, { type: 'error', error: 'Invalid JSON' });
      return;
    }

    switch (parsed.type) {
      case 'subscribe': {
        const eventTypes = parsed.eventTypes ?? [];
        for (const et of eventTypes) {
          conn.subscribedEvents.add(et);
        }
        console.log(
          `[WS] Client ${clientId} subscribed to: [${eventTypes.join(', ')}]`
        );
        this.sendTo(conn, {
          type: 'subscribed',
          eventTypes,
        });
        break;
      }

      case 'unsubscribe': {
        const eventTypes = parsed.eventTypes ?? [];
        for (const et of eventTypes) {
          conn.subscribedEvents.delete(et);
        }
        console.log(
          `[WS] Client ${clientId} unsubscribed from: [${eventTypes.join(', ')}]`
        );
        this.sendTo(conn, {
          type: 'unsubscribed',
          eventTypes,
        });
        break;
      }

      case 'ping': {
        conn.lastPing = Date.now();
        this.sendTo(conn, { type: 'pong' });
        break;
      }

      default: {
        this.sendTo(conn, {
          type: 'error',
          error: `Unknown message type: ${(parsed as any).type}`,
        });
      }
    }
  }

  private sendTo(conn: ClientConnection, message: ServerMessage): void {
    if (conn.ws.readyState === WebSocket.OPEN) {
      try {
        conn.ws.send(JSON.stringify(message));
      } catch (err: any) {
        console.warn(
          `[WS] Failed to send to ${conn.id}: ${err.message}`
        );
      }
    }
  }

  private closeConnection(id: string, conn: ClientConnection): void {
    try {
      if (conn.ws.readyState === WebSocket.OPEN || conn.ws.readyState === WebSocket.CONNECTING) {
        conn.ws.terminate();
      }
    } catch {
      // best-effort
    }
    this.clients.delete(id);
  }

  private startHeartbeat(): void {
    if (this.heartbeatTimer) return;

    this.heartbeatTimer = setInterval(() => {
      const now = Date.now();
      const staleThreshold = this.heartbeatIntervalMs * 2;

      for (const [id, conn] of this.clients) {
        if (conn.ws.readyState !== WebSocket.OPEN) continue;

        // Terminate stale connections (no pong in 2x heartbeat interval)
        if (now - conn.lastPing > staleThreshold) {
          console.warn(`[WS] Stale client detected, terminating: ${id}`);
          this.closeConnection(id, conn);
          continue;
        }

        // Send ping
        try {
          conn.ws.ping();
        } catch {
          this.closeConnection(id, conn);
        }
      }
    }, this.heartbeatIntervalMs);
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }
}
