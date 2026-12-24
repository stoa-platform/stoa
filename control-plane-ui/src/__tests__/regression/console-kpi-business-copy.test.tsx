// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { BusinessDashboard } from '../../pages/Business/BusinessDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

it('regression/console-kpi-business-copy: shows only what the API returns per tool', async () => {
  const api = { tool_name: 'orders', display_name: 'Orders', calls: 7 };
  server.use(
    http.get(`${config.api.baseUrl}/v1/*`, ({ request }) =>
      request.url.includes('/top-apis')
        ? HttpResponse.json([api])
        : HttpResponse.json({}, { status: 503 })
    )
  );
  renderWithProviders(<BusinessDashboard />);

  expect(await screen.findByText('7 calls')).toBeVisible();
  expect(document.body).not.toHaveTextContent(/18\.2%|156%|Growth Insights|0 tenants/);
});
