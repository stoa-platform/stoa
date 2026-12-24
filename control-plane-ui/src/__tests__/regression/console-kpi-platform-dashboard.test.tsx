// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { PlatformDashboard } from '../../pages/Dashboard/PlatformDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const base = `${config.api.baseUrl}/v1`;
const kpis = ['Requests (24h)', 'Error Rate (5m)', 'Latency P95 (5m)', 'Gateways'];
const down = () => HttpResponse.json({ detail: 'down' }, { status: 503 });
const vector = (value?: string) =>
  HttpResponse.json({
    status: 'success',
    data: {
      resultType: 'vector',
      result: value === undefined ? [] : [{ metric: { tool: 'orders' }, value: [1, value] }],
    },
  });

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderDashboard(query: () => Response, gatewaysUp: boolean, online = 0, total = 0) {
  server.use(
    http.get(`${base}/metrics/query`, query),
    http.get(`${base}/metrics/query_range`, down),
    http.get(`${base}/admin/gateways/health-summary`, () =>
      gatewaysUp
        ? HttpResponse.json({ online, offline: total - online, degraded: 0, total_gateways: total })
        : down()
    ),
    http.get(`${base}/admin/gateways`, () =>
      gatewaysUp ? HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20 }) : down()
    )
  );
  renderWithProviders(<PlatformDashboard />);
}

const card = async (label: string) => within(await screen.findByLabelText(label));

describe('regression/console-kpi-platform-dashboard', () => {
  it.each([
    ['Prometheus fails', down],
    ['the proxy returns an empty result', () => vector()],
    ['the value is NaN', () => vector('NaN')],
  ])('shows every KPI as unavailable when %s', async (_case, query) => {
    renderDashboard(query, false);

    for (const label of kpis) {
      expect(await (await card(label)).findByText('Unavailable')).toBeVisible();
      expect((await card(label)).getByText('—')).toBeVisible();
    }
    expect(screen.getByTestId('dashboard-metrics-unavailable')).toHaveTextContent(
      'Metrics unavailable'
    );
    expect(document.body).not.toHaveTextContent(/12\.8K|2\.30%|142|0\/0|sample data/i);
    expect(screen.queryByText('No gateways registered')).toBeNull();
    expect(screen.queryByText('No API traffic yet')).toBeNull();
  });

  it('keeps a real zero as zero', async () => {
    renderDashboard(() => vector('0'), true, 0, 2);

    expect(await (await card('Requests (24h)')).findByText('0')).toBeVisible();
    expect(await (await card('Error Rate (5m)')).findByText('0.00%')).toBeVisible();
    expect(await (await card('Latency P95 (5m)')).findByText('0')).toBeVisible();
    expect(await (await card('Gateways')).findByText('0/2')).toBeVisible();
    expect(await screen.findByText('0ms')).toBeVisible();
    expect(screen.queryByText('Unavailable')).toBeNull();
    expect(screen.queryByTestId('dashboard-metrics-unavailable')).toBeNull();
  });

  it('distinguishes an empty fleet from an unknown one', async () => {
    renderDashboard(() => vector('5'), true);

    expect(await (await card('Gateways')).findByText('0/0')).toBeVisible();
    expect((await card('Gateways')).getByText('No gateways registered')).toBeVisible();
  });
});
