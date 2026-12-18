// 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
'use client';

import { useNexusContext } from '@/app/providers';
import type { SignalDirection, SignalConfidence } from '@/lib/types';

function formatTimeAgo(timestamp: number): string {
  const diff = Date.now() - timestamp;
  const seconds = Math.floor(diff / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ago`;
}

function getDirectionBadge(direction: SignalDirection): string {
  if (direction === 'BUY' || direction === 'CLOSE_SELL') return 'badge-buy';
  return 'badge-sell';
}

function getDirectionLabel(direction: SignalDirection): string {
  return direction.replace('_', ' ');
}

function getConfidenceBadge(confidence: SignalConfidence): string {
  switch (confidence) {
    case 'HIGH': return 'badge-high';
    case 'MEDIUM': return 'badge-medium';
    case 'LOW': return 'badge-low';
  }
}

export default function SignalFeed() {
  const { signals } = useNexusContext();

  if (signals.length === 0) {
    return (
      <div className="card">
        <div className="card-header">
          <span className="card-title">Signal Feed</span>
        </div>
        <div className="empty-state">No signals yet</div>
      </div>
    );
  }

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title">Signal Feed</span>
        <span className="text-dim" style={{ fontSize: '12px' }}>
          {signals.length} signal{signals.length !== 1 ? 's' : ''}
        </span>
      </div>
      <div className="scroll-container">
        {signals.map((signal) => (
          <div className="signal-item" key={signal.id}>
            <span className={`badge ${getDirectionBadge(signal.direction)}`}
              style={{ minWidth: '70px', justifyContent: 'center' }}
            >
              {getDirectionLabel(signal.direction)}
            </span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontWeight: 700 }}>{signal.symbol}</span>
                <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                  {signal.strategy}
                </span>
                <span className={`badge ${getConfidenceBadge(signal.confidence)}`}>
                  {signal.confidence}
                </span>
              </div>
              <div style={{
                fontSize: '11px',
                color: 'var(--text-muted)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                marginTop: '2px',
              }}>
                {signal.reason}
              </div>
            </div>
            <div style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'flex-end',
              flexShrink: 0,
            }}>
              <span style={{ fontFamily: 'monospace', fontSize: '13px', fontWeight: 600 }}>
                {signal.price.toFixed(signal.price > 100 ? 2 : 5)}
              </span>
              <span style={{ fontSize: '11px', color: 'var(--text-dim)' }}>
                {formatTimeAgo(signal.timestamp)}
              </span>
              {signal.executed && (
                <span style={{ fontSize: '10px', color: 'var(--accent-buy)' }}>
                  ✓ Executed
                </span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
