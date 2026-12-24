// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { BusinessDashboard } from '../../pages/Business/BusinessDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const all = `${config.api.baseUrl}/v1/*`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it('regression/console-kpi-business: shows no invented value without data', async () => {
  server.use(http.get(all, () => HttpResponse.json({}, { status: 503 })));
  renderWithProviders(<BusinessDashboard />);

  // 4 KPIs, Apdex, DAU/MAU, session, gateway modes, top APIs
  expect(await screen.findAllByText('Unavailable')).toHaveLength(9);
  expect(document.body).not.toHaveTextContent(/0\.92|\d%|Edge MCP|Growth Insights/);
});

it('regression/console-kpi-business: keeps real zeros', async () => {
  const zero = { data: { result: [{ metric: {}, value: [1, '0'] }] } };
  const tenants = { active_tenants: 0, new_tenants_30d: 0, tenant_growth: 0 };
  server.use(
    http.get(all, ({ request }) => {
      const { pathname } = new URL(request.url);
      if (pathname.endsWith('/metrics/query')) return HttpResponse.json(zero);
      if (pathname.endsWith('/business/metrics')) return HttpResponse.json(tenants);
      if (pathname.endsWith('/top-apis')) return HttpResponse.json([]);
      return HttpResponse.json({ modes: [], total_gateways: 0 });
    })
  );
  renderWithProviders(<BusinessDashboard />);

  expect(await screen.findByText('0.00')).toBeVisible();
  expect(screen.getAllByText('0')).toHaveLength(5);
  expect(screen.getByText('No gateways registered')).toBeVisible();
  expect(screen.getByText('No API traffic yet')).toBeVisible();
  // Only DAU/MAU and session, which the API does not provide.
  expect(screen.getAllByText('Unavailable')).toHaveLength(2);
});
