// 📡 Signals → https://194-242-56-10.sslip.io/m/gh
import { NexusGateway } from './gateway';
import { GatewayConfig } from './types';

// ------------------------------------------------------------------
// Configuration from environment variables with sensible defaults
// ------------------------------------------------------------------

const config: GatewayConfig = {
  redisHost: process.env.REDIS_HOST ?? 'localhost',
  redisPort: parseInt(process.env.REDIS_PORT ?? '6379', 10),
  redisChannel: process.env.REDIS_CHANNEL ?? 'nexus:events',
  wsHost: process.env.WS_HOST ?? 'localhost',
  wsPort: parseInt(process.env.WS_PORT ?? '8901', 10),
  heartbeatIntervalMs: parseInt(
    process.env.HEARTBEAT_INTERVAL_MS ?? '30000',
    10
  ),
};

// ------------------------------------------------------------------
// Gateway bootstrap
// ------------------------------------------------------------------

async function main(): Promise<void> {
  console.log('===========================================');
  console.log('  NEXUS AUTO SYSTEM – Real-Time Gateway');
  console.log('===========================================');
  console.log(`  Redis   : ${config.redisHost}:${config.redisPort}`);
  console.log(`  Channel : ${config.redisChannel}`);
  console.log(`  WS      : ${config.wsHost}:${config.wsPort}`);
  console.log(`  Heartbeat : ${config.heartbeatIntervalMs}ms`);
  console.log('===========================================\n');

  const gateway = new NexusGateway(config);

  // Graceful shutdown handlers
  const shutdown = async (signal: string): Promise<void> => {
    console.log(`\n[Main] Received ${signal}, initiating graceful shutdown...`);
    const stats = gateway.getStats();
    console.log(
      `[Main] Final stats – uptime: ${(stats.uptimeMs / 1000).toFixed(1)}s, ` +
        `events received: ${stats.eventsReceived}, ` +
        `events broadcast: ${stats.eventsBroadcast}, ` +
        `clients: ${stats.connectedClients}`
    );

    await gateway.stop();
    process.exit(0);
  };

  process.on('SIGINT', () => void shutdown('SIGINT'));
  process.on('SIGTERM', () => void shutdown('SIGTERM'));

  // Unhandled rejections
  process.on('unhandledRejection', (reason) => {
    console.error('[Main] Unhandled rejection:', reason);
  });

  // Start the gateway
  await gateway.start();
}

main().catch((err) => {
  console.error('[Main] Fatal error during startup:', err);
  process.exit(1);
});
