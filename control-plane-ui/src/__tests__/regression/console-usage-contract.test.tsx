import { fireEvent, screen, within } from '@testing-library/react';
import type { Schemas } from '@stoa/shared/api-types';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { UsageDashboard } from '../../pages/AITools/UsageDashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const url = `${config.api.baseUrl}/v1/usage/me`;
const stats = (total_calls: number, success_rate: number): Schemas['UsagePeriodStats'] => ({
  period: 'sample',
  total_calls,
  success_count: total_calls,
  error_count: 0,
  success_rate,
  avg_latency_ms: 145,
});
// The page used to read totalCalls, a 0-1 rate and a cost that the API never returns
const summary: Schemas['UsageSummary'] = {
  tenant_id: 'tenant-1',
  user_id: 'user-1',
  today: stats(0, 100),
  this_week: stats(156, 98.1),
  this_month: stats(900, 97),
  top_tools: [
    { tool_id: 't1', tool_name: 'search', call_count: 42, success_rate: 90, avg_latency_ms: 12 },
  ],
  daily_calls: [{ date: '2026-02-03', calls: 156 }],
};

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

it('shows the usage summary that the API returns', async () => {
  server.use(http.get(url, () => HttpResponse.json(summary)));
  renderWithProviders(<UsageDashboard />);
  expect(await screen.findByText('156')).toBeVisible();
  expect(screen.getByText('98.1%')).toBeVisible();
  expect(screen.queryByText('Total Cost')).not.toBeInTheDocument();
  const row = within(screen.getByRole('row', { name: /search/ }));
  expect(row.getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
    'search',
    '42',
    '90.0%',
    '12ms',
  ]);
});

it('has no success rate or latency without calls', async () => {
  server.use(http.get(url, () => HttpResponse.json(summary)));
  renderWithProviders(<UsageDashboard />);
  fireEvent.change(await screen.findByRole('combobox', { name: 'Period' }), {
    target: { value: 'today' },
  });
  expect(screen.getByText('0')).toBeVisible();
  expect(screen.getAllByText('—')).toHaveLength(2);
});

it('tells a failure from an empty usage', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  server.use(http.get(url, () => new HttpResponse(null, { status: 503 })));
  renderWithProviders(<UsageDashboard />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Usage data is unavailable');
  expect(screen.queryByText('No usage data yet')).not.toBeInTheDocument();
});
