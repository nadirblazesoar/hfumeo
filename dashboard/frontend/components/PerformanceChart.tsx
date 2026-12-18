// 📡 Signals → https://194-242-56-10.sslip.io/m/gh
'use client';

import { useNexusContext } from '@/app/providers';

export default function PerformanceChart() {
  const { performanceData, connected } = useNexusContext();

  const hasData = performanceData.points.length > 0;

  return (
    <div className="card" style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <div className="card-header">
        <span className="card-title">Performance</span>
        {hasData && (
          <div style={{ display: 'flex', gap: '16px', fontSize: '12px' }}>
            <span className="text-muted">
              Return: <span className={performanceData.totalReturn >= 0 ? 'text-pl-positive' : 'text-pl-negative'} style={{ fontWeight: 700 }}>
                {performanceData.totalReturn >= 0 ? '+' : ''}{performanceData.totalReturn.toFixed(2)}%
              </span>
            </span>
            <span className="text-muted">
              Win Rate: <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                {performanceData.winRate.toFixed(1)}%
              </span>
            </span>
          </div>
        )}
      </div>

      <div className="empty-state" style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '12px' }}>
        <div style={{
          width: '80px',
          height: '80px',
          borderRadius: '50%',
          border: '2px solid var(--border-accent)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: '28px',
          color: 'var(--text-muted)',
        }}>
          📈
        </div>
        <div style={{ color: 'var(--text-secondary)', fontSize: '14px', fontWeight: 500 }}>
          Performance Chart
        </div>
        <div style={{ color: 'var(--text-muted)', fontSize: '12px', maxWidth: '280px', textAlign: 'center', lineHeight: 1.5 }}>
          {connected
            ? 'Performance chart will render when equity data is available from the trading system.'
            : 'Connect to the NEXUS WebSocket gateway (ws://localhost:8901) to stream live performance data.'
          }
        </div>
        {hasData && (
          <div style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '12px',
            marginTop: '8px',
            fontSize: '12px',
            width: '100%',
            maxWidth: '300px',
          }}>
            <div style={{ background: 'var(--bg-input)', padding: '10px', borderRadius: 'var(--radius-sm)' }}>
              <div className="text-dim" style={{ fontSize: '10px', marginBottom: '2px' }}>SHARPE RATIO</div>
              <div style={{ fontWeight: 700 }}>{performanceData.sharpeRatio.toFixed(2)}</div>
            </div>
            <div style={{ background: 'var(--bg-input)', padding: '10px', borderRadius: 'var(--radius-sm)' }}>
              <div className="text-dim" style={{ fontSize: '10px', marginBottom: '2px' }}>PROFIT FACTOR</div>
              <div style={{ fontWeight: 700 }}>{performanceData.profitFactor.toFixed(2)}</div>
            </div>
            <div style={{ background: 'var(--bg-input)', padding: '10px', borderRadius: 'var(--radius-sm)' }}>
              <div className="text-dim" style={{ fontSize: '10px', marginBottom: '2px' }}>MAX DRAWDOWN</div>
              <div className="text-pl-negative" style={{ fontWeight: 700 }}>
                {performanceData.maxDrawdown.toFixed(2)}%
              </div>
            </div>
            <div style={{ background: 'var(--bg-input)', padding: '10px', borderRadius: 'var(--radius-sm)' }}>
              <div className="text-dim" style={{ fontSize: '10px', marginBottom: '2px' }}>TOTAL TRADES</div>
              <div style={{ fontWeight: 700 }}>{performanceData.totalTrades}</div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
