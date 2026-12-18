// 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
'use client';

import { useNexusContext } from '@/app/providers';

function ProgressBar({
  label,
  value,
  max,
  invert = false,
 unit = '$',
}: {
  label: string;
  value: number;
  max: number;
  invert?: boolean;
  unit?: string;
}) {
  const absMax = Math.abs(max);
  const ratio = absMax > 0 ? Math.min(Math.abs(value) / absMax, 1) : 0;
  const percent = (ratio * 100).toFixed(1);

  let color: string;
  if (invert) {
    // For drawdown / loss: higher = worse
    if (ratio > 0.8) color = 'var(--accent-sell)';
    else if (ratio > 0.5) color = 'var(--accent-warn)';
    else color = 'var(--accent-buy)';
  } else {
    if (ratio > 0.8) color = 'var(--accent-warn)';
    else color = 'var(--accent-info)';
  }

  const displayValue = value >= 0 ? `+${value.toFixed(2)}` : value.toFixed(2);

  return (
    <div style={{ marginBottom: '14px' }}>
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        marginBottom: '4px',
      }}>
        <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>{label}</span>
        <span style={{
          fontSize: '12px',
          fontFamily: 'monospace',
          fontWeight: 600,
          color,
        }}>
          {unit}{displayValue}
        </span>
      </div>
      <div className="progress-bar">
        <div
          className="progress-fill"
          style={{ width: `${percent}%`, background: color }}
        />
      </div>
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        marginTop: '2px',
        fontSize: '10px',
        color: 'var(--text-dim)',
      }}>
        <span>{unit}0.00</span>
        <span>{percent}%</span>
        <span>Limit: {unit}{max.toFixed(2)}</span>
      </div>
    </div>
  );
}

export default function RiskGauge() {
  const { riskState } = useNexusContext();
  const {
    dailyPL,
    dailyPLLimit,
    currentDrawdown,
    maxDrawdownLimit,
    riskPaused,
    riskPauseReason,
    openPositionsCount,
    totalExposure,
    maxExposure,
  } = riskState;

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title">Risk Metrics</span>
        {riskPaused && (
          <span className="badge badge-error">RISK PAUSED</span>
        )}
      </div>

      {riskPaused && riskPauseReason && (
        <div style={{
          padding: '8px 10px',
          marginBottom: '12px',
          background: 'var(--accent-sell-dim)',
          borderRadius: 'var(--radius-sm)',
          fontSize: '12px',
          color: 'var(--accent-sell)',
          borderLeft: '3px solid var(--accent-sell)',
        }}>
          ⚠ {riskPauseReason}
        </div>
      )}

      <ProgressBar
        label="Daily P/L"
        value={dailyPL}
        max={Math.abs(dailyPLLimit)}
        invert={dailyPL < 0}
      />

      <ProgressBar
        label="Max Drawdown"
        value={currentDrawdown}
        max={Math.abs(maxDrawdownLimit)}
        invert
      />

      <ProgressBar
        label="Exposure"
        value={totalExposure}
        max={maxExposure}
      />

      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        paddingTop: '8px',
        borderTop: '1px solid var(--border-color)',
        fontSize: '12px',
      }}>
        <span className="text-muted">Open Positions</span>
        <span style={{ fontWeight: 600, fontFamily: 'monospace' }}>
          {openPositionsCount}
        </span>
      </div>
    </div>
  );
}
