import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { ThroughputChart } from '../../pages/CallFlow/components/ThroughputChart';
import { renderWithProviders } from '../../test/helpers';

const rechartsStub = vi.hoisted(() => ({ areaChartData: [] as unknown[] }));

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  AreaChart: ({ data, children }: { data: unknown; children: ReactNode }) => {
    rechartsStub.areaChartData.push(data);
    return <div>{children}</div>;
  },
  Area: () => null,
  XAxis: () => null,
  YAxis: () => null,
  CartesianGrid: () => null,
  Tooltip: () => null,
  Legend: () => null,
}));

describe('regression/CAB-2837', () => {
  it('passes one chronologically sorted row per second with both series values to AreaChart', () => {
    renderWithProviders(
      <ThroughputChart
        series={[
          {
            label: 'Proxy',
            color: '#10B981',
            data: [
              { timestamp: 1_700_000_001.8, value: 5 },
              { timestamp: 1_700_000_000.4, value: 2 },
            ],
          },
          {
            label: 'Sidecar',
            color: '#6366F1',
            data: [
              { timestamp: 1_700_000_001.2, value: 7 },
              { timestamp: 1_700_000_000.9, value: 3 },
            ],
          },
        ]}
        timeRange="1h"
      />
    );

    const lastRender = rechartsStub.areaChartData[rechartsStub.areaChartData.length - 1];
    expect(lastRender).toEqual([
      { timestamp: 1_700_000_000, Proxy: 2, Sidecar: 3 },
      { timestamp: 1_700_000_001, Proxy: 5, Sidecar: 7 },
    ]);
  });
});
