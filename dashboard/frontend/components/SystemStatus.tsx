// 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
'use client';

import { useNexusContext } from '@/app/providers';
import type { SystemPhase } from '@/lib/types';

function formatUptime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

function getPhaseStyle(phase: SystemPhase): string {
  if (phase === 'TRADING') return 'phase-badge trading';
  if (phase === 'ERROR' || phase === 'SHUTTING_DOWN') return 'phase-badge error';
  if (
    phase === 'WAITING_FOR_MARKET' ||
    phase === 'MARKET_CLOSED' ||
    phase === 'POST_MARKET'
  )
    return 'phase-badge idle';
  return 'phase-badge warning';
}

function getPhaseLabel(phase: SystemPhase): string {
  return phase.replace(/_/g, ' ');
}

function connectionStatusClass(status: string): string {
  if (status === 'connected') return 'connected';
  if (status === 'error') return 'error';
  return 'disconnected';
}

export default function SystemStatus() {
  const { systemState } = useNexusContext();
  const { phase, uptime, connections, dailyPL, totalTrades } = systemState;

  const plColor = dailyPL >= 0 ? 'text-pl-positive' : 'text-pl-negative';
  const plSign = dailyPL >= 0 ? '+' : '';

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '24px', flexWrap: 'wrap', width: '100%' }}>
      {/* Phase */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        <span className={getPhaseStyle(phase)}>{getPhaseLabel(phase)}</span>
      </div>

      {/* Uptime */}
      <div className="stat-item">
        <span className="stat-label">Uptime</span>
        <span className="stat-value" style={{ color: 'var(--text-primary)', fontSize: '15px' }}>
          {formatUptime(uptime)}
        </span>
      </div>

      {/* Connections */}
      <div style={{ display: 'flex', gap: '14px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '12px' }}>
          <span className={`status-dot ${connectionStatusClass(connections.mt5)}`} />
          <span className="text-muted">MT5</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '12px' }}>
          <span className={`status-dot ${connectionStatusClass(connections.database)}`} />
          <span className="text-muted">DB</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '12px' }}>
          <span className={`status-dot ${connectionStatusClass(connections.browser)}`} />
          <span className="text-muted">Browser</span>
        </div>
      </div>

      {/* Daily P/L */}
      <div className="stat-item">
        <span className="stat-label">Daily P/L</span>
        <span className={`stat-value ${plColor}`}>{plSign}${dailyPL.toFixed(2)}</span>
      </div>

      {/* Total Trades */}
      <div className="stat-item">
        <span className="stat-label">Trades</span>
        <span className="stat-value" style={{ color: 'var(--text-primary)', fontSize: '15px' }}>
          {totalTrades}
        </span>
      </div>

      {/* Version */}
      <div style={{ marginLeft: 'auto', fontSize: '11px', color: 'var(--text-dim)' }}>
        v{systemState.version}
      </div>
    </div>
  );
}
