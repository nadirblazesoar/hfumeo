'use client';

import { useNexusContext } from '@/app/providers';
import type { AgentStatus } from '@/lib/types';

function getStatusBadge(status: AgentStatus): string {
  switch (status) {
    case 'RUNNING':
      return 'badge-running';
    case 'STOPPED':
      return 'badge-stopped';
    case 'ERROR':
      return 'badge-error';
    case 'PAUSED':
      return 'badge-paused';
  }
}

export default function AgentMonitor() {
  const { agents } = useNexusContext();

  const runningCount = agents.filter((a) => a.status === 'RUNNING').length;

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title">Agent Monitor</span>
        <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
          {runningCount}/{agents.length} running
        </span>
      </div>

      <div>
        {agents.map((agent) => (
          <div className="agent-item" key={agent.name}>
            <div className="agent-info">
              <div className="agent-name">{agent.name}</div>
              <div className="agent-desc">{agent.description}</div>
            </div>
            <span className={`badge ${getStatusBadge(agent.status)}`}>
              {agent.status}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
