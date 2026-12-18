// 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
'use client';

import { NexusProvider, useNexusContext } from './providers';
import SystemStatus from '@/components/SystemStatus';
import PositionTable from '@/components/PositionTable';
import SignalFeed from '@/components/SignalFeed';
import RiskGauge from '@/components/RiskGauge';
import AgentMonitor from '@/components/AgentMonitor';
import PerformanceChart from '@/components/PerformanceChart';
import EventLog from '@/components/EventLog';

function Dashboard() {
  const { connected } = useNexusContext();

  return (
    <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* Header */
      <header
        style={{
          background: 'var(--bg-header)',
          borderBottom: '1px solid var(--border-color)',
          padding: '12px 20px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexShrink: 0,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <span style={{ fontSize: '20px', fontWeight: 800, letterSpacing: '0.12em' }}>
            NEXUS
          </span>
          <span
            style={{
              fontSize: '20px',
              fontWeight: 300,
              letterSpacing: '0.12em',
              color: 'var(--text-secondary)',
            }}
          >
            AUTO SYSTEM
          </span>
        </div>
        <div className="ws-indicator">
          <span
            className={`status-dot ${connected ? 'connected' : 'disconnected'}`}
          />
          <span style={{ color: connected ? 'var(--accent-buy)' : 'var(--text-muted)' }}>
            {connected ? 'LIVE' : 'OFFLINE'}
          </span>
        </div>
      </header>

      {/* Main Dashboard Grid */}
      <main className="dashboard-grid" style={{ flex: 1 }}>
        {/* Top bar spans full width */}
        <div className="top-bar">
          <SystemStatus />
        </div>

        {/* Left panel */}
        <div className="left-panel" style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <PositionTable />
          <SignalFeed />
        </div>

        {/* Center panel */}
        <div className="center-panel">
          <PerformanceChart />
        </div>

        {/* Right panel */}
        <div className="right-panel" style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <RiskGauge />
          <AgentMonitor />
          <EventLog />
        </div>
      </main>
    </div>
  );
}

export default function Page() {
  return (
    <NexusProvider>
      <Dashboard />
    </NexusProvider>
  );
}
