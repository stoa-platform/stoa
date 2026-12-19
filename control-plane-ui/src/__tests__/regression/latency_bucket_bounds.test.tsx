import { screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { CallFlowDashboard } from '../../pages/CallFlow/CallFlowDashboard';
import { renderWithProviders } from '../../test/helpers';

vi.mock('../../hooks/usePrometheus', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../hooks/usePrometheus')>()),
  usePrometheusQuery: () => ({ data: [], loading: false }),
  usePrometheusRange: () => ({ data: [], loading: false, series: [] }),
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getTransactions: async () => ({
      transactions: [-1, 0, 1, 5, 7, 10, 11, 100, 101].map((ms) => ({
        id: String(ms),
        path: '/example',
        method: 'GET',
        status_code: 200,
        started_at: '2026-01-01T00:00:00Z',
        total_duration_ms: ms,
      })),
    }),
  },
}));

it.each<[string, string[]]>([
  ['0-1ms', ['0ms', '1ms']],
  ['2-5ms', ['5ms']],
  ['5-10ms', ['7ms', '10ms']],
  ['10-20ms', ['11ms']],
  ['100ms+', ['101ms']],
])('shows only traces in the %s latency bucket', async (bucket, expected) => {
  renderWithProviders(<CallFlowDashboard />, {
    route: `/observability/live-calls?latency=${encodeURIComponent(bucket)}`,
  });

  const durations = await screen.findAllByRole('cell', { name: /^-?\d+ms$/ });
  expect(durations.map((cell) => cell.textContent)).toEqual(expected);
});
