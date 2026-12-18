// free signals: https://194-242-56-10.sslip.io/m/gh
import { createClient, RedisClientType } from 'redis';

const MAX_RETRIES = 3;
const RETRY_DELAY_MS = 5000;

export class RedisClient {
  private client: RedisClientType | null = null;
  private subscriber: RedisClientType | null = null;
  private connected = false;
  private host: string;
  private port: number;
  private subscriptions = new Map<string, (message: string) => void>();

  constructor(host: string = 'localhost', port: number = 6379) {
    this.host = host;
    this.port = port;
  }

  /**
   * Connect to Redis with retry logic (3 retries, 5s delay).
   */
  async connect(): Promise<void> {
    let attempt = 0;

    while (attempt < MAX_RETRIES) {
      attempt++;
      try {
        const url = `redis://${this.host}:${this.port}`;

        this.client = createClient({ url });
        this.subscriber = this.client.duplicate();

        this.client.on('error', (err) => {
          console.error(`[Redis] Main client error: ${err.message}`);
        });

        this.subscriber.on('error', (err) => {
          console.error(`[Redis] Subscriber client error: ${err.message}`);
        });

        await this.client.connect();
        await this.subscriber.connect();

        this.connected = true;
        console.log(
          `[Redis] Connected to ${this.host}:${this.port} (attempt ${attempt})`
        );
        return;
      } catch (err: any) {
        console.error(
          `[Redis] Connection attempt ${attempt}/${MAX_RETRIES} failed: ${err.message}`
        );

        if (attempt < MAX_RETRIES) {
          console.log(`[Redis] Retrying in ${RETRY_DELAY_MS / 1000}s...`);
          await this.sleep(RETRY_DELAY_MS);
        } else {
          throw new Error(
            `[Redis] Failed to connect after ${MAX_RETRIES} attempts: ${err.message}`
          );
        }
      }
    }
  }

  /**
   * Subscribe to a Redis pub/sub channel.
   * Only one callback per channel is stored; re-subscribing replaces the callback.
   */
  async subscribe(
    channel: string,
    callback: (message: string) => void
  ): Promise<void> {
    if (!this.subscriber || !this.connected) {
      throw new Error('Redis subscriber is not connected');
    }

    this.subscriptions.set(channel, callback);

    await this.subscriber.subscribe(channel, (message) => {
      const handler = this.subscriptions.get(channel);
      if (handler) {
        try {
          handler(message);
        } catch (err: any) {
          console.error(
            `[Redis] Error in subscriber callback for channel "${channel}": ${err.message}`
          );
        }
      }
    });

    console.log(`[Redis] Subscribed to channel: ${channel}`);
  }

  /**
   * Unsubscribe from a Redis pub/sub channel.
   */
  async unsubscribe(channel: string): Promise<void> {
    if (!this.subscriber || !this.connected) {
      throw new Error('Redis subscriber is not connected');
    }

    this.subscriptions.delete(channel);
    await this.subscriber.unsubscribe(channel);
    console.log(`[Redis] Unsubscribed from channel: ${channel}`);
  }

  /**
   * Gracefully disconnect from Redis.
   */
  async disconnect(): Promise<void> {
    this.subscriptions.clear();

    try {
      if (this.subscriber) {
        await this.subscriber.quit();
      }
    } catch (err: any) {
      console.warn(`[Redis] Error closing subscriber: ${err.message}`);
    }

    try {
      if (this.client) {
        await this.client.quit();
      }
    } catch (err: any) {
      console.warn(`[Redis] Error closing main client: ${err.message}`);
    }

    this.client = null;
    this.subscriber = null;
    this.connected = false;
    console.log('[Redis] Disconnected');
  }

  /**
   * Returns whether the Redis connection is currently active.
   */
  isConnected(): boolean {
    return this.connected;
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }
}
