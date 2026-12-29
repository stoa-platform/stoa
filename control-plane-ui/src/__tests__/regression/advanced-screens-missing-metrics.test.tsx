// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: usage and gateway mode screens must not show a missing value as zero.
 *
 * Root cause: missing series and failed requests were coerced with `|| 0`, so an unknown latency
 * read as "0ms", unknown errors as "0.0%", and an unreachable API as an empty gateway fleet.
 *
 * Invariant: an unknown value shows a placeholder, a measured zero stays a zero.
 */
import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { AnalyticsDashboard } from '../../pages/AnalyticsDashboard/AnalyticsDashboard';
import { GatewayModesDashboard } from '../../pages/Gateways/GatewayModesDashboard';
import { TenantDashboard } from '../../pages/TenantDashboard/TenantDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

type Series = [labels: Record<string, string>, value: string][];

const down = () => HttpResponse.json({ detail: 'down' }, { status: 503 });
const vector = (series: Series) =>
  HttpResponse.json({
    status: 'success',
    data: { result: series.map(([metric, value]) => ({ metric, value: [1, value] })) },
  });

/** `answer` returns the series of a query, or null when the query fails. */
function mockMetrics(answer: (query: string) => Series | null) {
  server.use(
    http.get('*/v1/metrics/query_range', () => vector([])),
    http.get('*/v1/metrics/query', ({ request }) => {
      const series = answer(new URL(request.url).searchParams.get('query') ?? '');
      return series ? vector(series) : down();
    }),
    http.get('*/v1/business/top-apis', () => HttpResponse.json([])),
    http.get('*/v1/tenants/:tenant/executions/taxonomy', () => HttpResponse.json({ items: [] }))
  );
}

const card = async (label: RegExp) => within(await screen.findByLabelText(label));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/advanced-screens-missing-metrics', () => {
  it('My Usage does not turn missing series into 0ms or throttling', async () => {
    mockMetrics((query) => (query.startsWith('topk(') ? [[{ tool: 'orders' }, '12']] : []));
    renderWithProviders(<TenantDashboard />);

    expect(await screen.findByText('12 calls')).toBeVisible();
    expect(screen.queryByText('0ms avg')).toBeNull();
    const rateLimit = await card(/^Rate Limit Hits/);
    expect(rateLimit.getByText('--')).toBeVisible();
    expect(rateLimit.getByText('No data')).toBeVisible();
    expect(screen.queryByText('Requests throttled')).toBeNull();
  });

  it('My Usage keeps a measured zero', async () => {
    mockMetrics((query) =>
      query.includes('by (tool)') ? [[{ tool: 'orders' }, '0']] : [[{}, '0']]
    );
    renderWithProviders(<TenantDashboard />);

    expect(await screen.findByText('0ms avg')).toBeVisible();
    const rateLimit = await card(/^Rate Limit Hits/);
    expect(rateLimit.getByText('0')).toBeVisible();
    expect(rateLimit.getByText('No throttling')).toBeVisible();
  });

  it('Usage Analytics shows unknown errors and latency as missing', async () => {
    mockMetrics((query) => {
      if (/status="error"|duration/.test(query)) return null;
      return [[query.includes('by (tool)') ? { tool: 'orders' } : { consumer_id: 'acme' }, '12']];
    });
    server.use(http.get('*/v1/tenants/:tenant/executions/taxonomy', down));
    renderWithProviders(<AnalyticsDashboard />);

    expect(await screen.findByText('-- err')).toBeVisible();
    const consumer = await screen.findByRole('row', { name: /^acme/ });
    expect(
      within(consumer)
        .getAllByRole('cell')
        .map((cell) => cell.textContent)
    ).toEqual(['acme', '12', '--', '--', '--']);
    expect(await screen.findByText('Error distribution is unavailable')).toBeVisible();
    expect(screen.queryByText('No errors')).toBeNull();
  });

  it('Usage Analytics reads an absent error series as zero errors', async () => {
    mockMetrics((query) => {
      if (query.includes('status="error"')) return [];
      return [[query.includes('by (tool)') ? { tool: 'orders' } : { consumer_id: 'acme' }, '2']];
    });
    renderWithProviders(<AnalyticsDashboard />);

    expect(await screen.findByRole('row', { name: 'acme 2 0 0.0% 2000ms' })).toBeVisible();
    expect(await screen.findByText('No errors')).toBeVisible();
    expect(screen.queryByText('-- err')).toBeNull();
  });

  it('Usage Analytics does not count calls without a consumer as one consumer', async () => {
    const queries: string[] = [];
    mockMetrics((query) => {
      queries.push(query);
      return [];
    });
    renderWithProviders(<AnalyticsDashboard />);

    expect(await screen.findByText('No consumer data')).toBeVisible();
    const filters = queries.join('\n').match(/consumer_id!.*?"[^"]*"/g) ?? [];
    expect(new Set(filters)).toEqual(new Set(['consumer_id!~"unknown|"']));
  });

  it('Gateway Modes does not report an empty fleet when the API is down', async () => {
    server.use(http.get('*/v1/admin/gateways/modes/stats', down));
    renderWithProviders(<GatewayModesDashboard />);

    expect(await screen.findByRole('button', { name: 'Retry' })).toBeVisible();
    expect(screen.getAllByText('—')).toHaveLength(1 + 5 * 4);
    expect(screen.queryByText('0')).toBeNull();
  });

  it('Gateway Modes counts a mode missing from a loaded answer as zero', async () => {
    const modes = [{ mode: 'proxy', total: 3, online: 1, offline: 1, degraded: 1 }];
    server.use(
      http.get('*/v1/admin/gateways/modes/stats', () =>
        HttpResponse.json({ modes, total_gateways: 3 })
      )
    );
    renderWithProviders(<GatewayModesDashboard />);

    expect(await screen.findAllByText('0')).toHaveLength(4 * 4);
    expect(screen.queryByText('—')).toBeNull();
  });
});
