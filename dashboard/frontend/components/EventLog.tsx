// 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
'use client';

import { useNexusContext } from '@/app/providers';
import type { EventLogLevel } from '@/lib/types';

function formatTimestamp(ts: number): string {
  const d = new Date(ts);
  return d.toLocaleTimeString('en-US', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function getLevelClass(level: EventLogLevel): string {
  switch (level) {
    case 'INFO':
      return 'event-level info';
    case 'WARN':
      return 'event-level warn';
    case 'ERROR':
      return 'event-level error';
    case 'DEBUG':
      return 'event-level debug';
  }
}

export default function EventLog() {
  const { eventLog } = useNexusContext();

  if (eventLog.length === 0) {
    return (
      <div className="card">
        <div className="card-header">
          <span className="card-title">Event Log</span>
        </div>
        <div className="empty-state">No events</div>
      </div>
    );
  }

  return (
    <div className="card" style={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
      <div className="card-header">
        <span className="card-title">Event Log</span>
        <span className="text-dim" style={{ fontSize: '12px' }}>
          {eventLog.length} events
        </span>
      </div>
      <div className="scroll-container" style={{ flex: 1 }}>
        {eventLog.map((entry) => (
          <div className="event-item" key={entry.id}>
            <span className="event-timestamp">
              {formatTimestamp(entry.timestamp)}
            </span>
            <span className={getLevelClass(entry.level)}>
              {entry.level}
            </span>
            <span className="event-source">{entry.source}</span>
            <span className="event-message">{entry.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
