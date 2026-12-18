'use client';

import { useNexusContext } from '@/app/providers';

export default function PositionTable() {
  const { positions } = useNexusContext();

  if (positions.length === 0) {
    return (
      <div className="card">
        <div className="card-header">
          <span className="card-title">Open Positions</span>
          <span className="text-dim" style={{ fontSize: '12px' }}>0 positions</span>
        </div>
        <div className="empty-state">No open positions</div>
      </div>
    );
  }

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title">Open Positions</span>
        <span className="text-dim" style={{ fontSize: '12px' }}>
          {positions.length} position{positions.length !== 1 ? 's' : ''}
        </span>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Ticket</th>
              <th>Symbol</th>
              <th>Dir</th>
              <th>Vol</th>
              <th>Open</th>
              <th>Current</th>
              <th>P/L</th>
              <th>SL</th>
              <th>TP</th>
            </tr>
          </thead>
          <tbody>
            {positions.map((pos) => {
              const plColor = pos.pl >= 0 ? 'text-pl-positive' : 'text-pl-negative';
              const dirClass = pos.direction === 'BUY' ? 'badge-buy' : 'badge-sell';
              const plSign = pos.pl >= 0 ? '+' : '';

              return (
                <tr key={pos.ticket}>
                  <td style={{ fontFamily: 'monospace', color: 'var(--text-secondary)' }}>
                    {pos.ticket}
                  </td>
                  <td style={{ fontWeight: 600 }}>{pos.symbol}</td>
                  <td>
                    <span className={`badge ${dirClass}`}>{pos.direction}</span>
                  </td>
                  <td>{pos.volume.toFixed(2)}</td>
                  <td style={{ fontFamily: 'monospace' }}>{pos.openPrice.toFixed(5)}</td>
                  <td style={{ fontFamily: 'monospace' }}>{pos.currentPrice.toFixed(5)}</td>
                  <td className={plColor} style={{ fontWeight: 700, fontFamily: 'monospace' }}>
                    {plSign}{pos.pl.toFixed(2)}
                  </td>
                  <td style={{ fontFamily: 'monospace', color: 'var(--text-muted)' }}>
                    {pos.sl.toFixed(5)}
                  </td>
                  <td style={{ fontFamily: 'monospace', color: 'var(--text-muted)' }}>
                    {pos.tp.toFixed(5)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
