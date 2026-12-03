import type { ReactNode } from 'react';
import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { ThroughputChart } from './ThroughputChart';

// Shared Recharts stub: records the exact `data` prop passed to AreaChart.
const rechartsStub = vi.hoisted(() => ({ areaChartData: [] as unknown[] }));

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  AreaChart: ({ data, children }: { data: unknown; children: ReactNode }) => {
    rechartsStub.areaChartData.push(data);
    return <div data-testid="area-chart">{children}</div>;
  },
  Area: () => null,
  XAxis: () => null,
  YAxis: () => null,
  CartesianGrid: () => null,
  Tooltip: () => null,
  Legend: () => null,
}));

const emptyMessage = 'No throughput data for 1h';
const proxyMode = { label: 'Proxy', color: '#10B981' };

describe('ThroughputChart', () => {
  beforeEach(() => {
    rechartsStub.areaChartData.length = 0;
  });

  it.each([
    { scenario: 'no series', series: [] },
    { scenario: 'null data', series: [{ ...proxyMode, data: null }] },
    { scenario: 'an empty data array', series: [{ ...proxyMode, data: [] }] },
  ])('shows the range-specific empty message with $scenario', ({ series }) => {
    renderWithProviders(<ThroughputChart series={series} timeRange="1h" />);

    expect(screen.getByText(emptyMessage)).toBeInTheDocument();
  });

  it('hides the empty message when a series has points', () => {
    renderWithProviders(
      <ThroughputChart
        series={[
          { label: 'Sidecar', color: '#6366F1', data: null },
          { ...proxyMode, data: [{ timestamp: 1_700_000_000, value: 12 }] },
        ]}
        timeRange="1h"
      />
    );

    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });

  it('merges out-of-order fractional points from two series into one sorted row per second', () => {
    renderWithProviders(
      <ThroughputChart
        series={[
          {
            ...proxyMode,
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
