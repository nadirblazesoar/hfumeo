'use client';

import React, { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useNexusEvents } from '@/hooks/useNexusEvents';
import type {
  SystemState,
  Position,
  Signal,
  AgentState,
  RiskState,
  PerformanceData,
  EventLogEntry,
} from '@/lib/types';

interface NexusContextType {
  connected: boolean;
  systemState: SystemState;
  positions: Position[];
  signals: Signal[];
  agents: AgentState[];
  riskState: RiskState;
  performanceData: PerformanceData;
  eventLog: EventLogEntry[];
}

const NexusContext = createContext<NexusContextType | null>(null);

export function useNexusContext(): NexusContextType {
  const ctx = useContext(NexusContext);
  if (!ctx) {
    throw new Error('useNexusContext must be used within NexusProvider');
  }
  return ctx;
}

export function NexusProvider({ children }: { children: ReactNode }) {
  const nexus = useNexusEvents();

  const value = useMemo(() => nexus, [nexus]);

  return (
    <NexusContext.Provider value={value}>{children}</NexusContext.Provider>
  );
}
