// 📡 Signals → https://194-242-56-10.sslip.io/m/gh
import { RedisClient } from './redis-client';
import { NexusWebSocketServer } from './websocket-server';
import {
  BROADCAST_ALL_EVENTS,
  GatewayConfig,
  NexusEvent,
} from './types';

export class NexusGateway {
  private redis: RedisClient;
  private wsServer: NexusWebSocketServer;
  private config: GatewayConfig;
  private running = false;
  private eventsReceived = 0;
  private eventsBroadcast = 0;
  private startedAt: number | null = null;

  constructor(config: GatewayConfig) {
    this.config = config;
    this.redis = new RedisClient(config.redisHost, config.redisPort);
    this.wsServer = new NexusWebSocketServer(config.heartbeatIntervalMs);
  }

  /**
   * Start the gateway: connect to Redis and start the WebSocket server.
   */
  async start(): Promise<void> {
    console.log('[Gateway] Starting NEXUS Real-Time Gateway...');

    // 1. Connect to Redis
    await this.redis.connect();

    // 2. Subscribe to the Redis channel
    await this.redis.subscribe(this.config.redisChannel, (message) => {
      this.onRedisMessage(message);
    });

    // 3. Start WebSocket server
    await this.wsServer.start(this.config.wsPort, this.config.wsHost);

    this.running = true;
    this.startedAt = Date.now();
    console.log('[Gateway] NEXUS Real-Time Gateway is running');
  }

  /**
   * Stop the gateway gracefully.
   */
  async stop(): Promise<void> {
    if (!this.running) return;
    this.running = false;

    console.log('[Gateway] Shutting down...');

    try {
      await this.wsServer.stop();
    } catch (err: any) {
      console.error(`[Gateway] Error stopping WS server: ${err.message}`);
    }

    try {
      await this.redis.disconnect();
    } catch (err: any) {
      console.error(`[Gateway] Error disconnecting Redis: ${err.message}`);
    }

    console.log('[Gateway] Shutdown complete');
  }

  /**
   * Returns runtime statistics about the gateway.
   */
  getStats() {
    return {
      running: this.running,
      uptimeMs: this.startedAt ? Date.now() - this.startedAt : 0,
      eventsReceived: this.eventsReceived,
      eventsBroadcast: this.eventsBroadcast,
      connectedClients: this.wsServer.getClientCount(),
      redisConnected: this.redis.isConnected(),
      config: {
        redisChannel: this.config.redisChannel,
        wsHost: this.config.wsHost,
        wsPort: this.config.wsPort,
      },
    };
  }

  // ------------------------------------------------------------------
  // Private
  // ------------------------------------------------------------------

  /**
   * Handle an incoming message from the Redis pub/sub channel.
   */
  private onRedisMessage(message: string): void {
    this.eventsReceived++;

    let event: NexusEvent;
    try {
      event = JSON.parse(message) as NexusEvent;
    } catch (err: any) {
      console.error(
        `[Gateway] Failed to parse Redis message as NexusEvent: ${err.message}`
      );
      return;
    }

    // Validate minimum required fields
    if (!event.event_type || !event.event_id) {
      console.error(
        `[Gateway] Invalid NexusEvent: missing event_type or event_id – ${message.substring(0, 120)}`
      );
      return;
    }

    const isBroadcastAll = BROADCAST_ALL_EVENTS.includes(event.event_type);

    if (isBroadcastAll) {
      // Critical events go to EVERYONE
      this.wsServer.broadcast(event);
      this.eventsBroadcast++;
      console.log(
        `[Gateway] Broadcast-all event: ${event.event_type} (event_id: ${event.event_id})`
      );
    } else {
      // Regular events go only to subscribers of this event_type
      this.wsServer.broadcastToSubscribers(event.event_type, event);
      this.eventsBroadcast++;
    }
  }
}
