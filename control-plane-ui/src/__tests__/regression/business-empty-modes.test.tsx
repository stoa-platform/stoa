// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { BusinessDashboard } from '../../pages/Business';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

it('shows 0% for each gateway mode when all totals are zero', async () => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  const modes = [
    { mode: 'edge-mcp', total: 0 },
    { mode: 'proxy', total: 0 },
  ];
  const base = config.api.baseUrl;
  server.use(
    http.get(`${base}/v1/admin/gateways/modes/stats`, () => HttpResponse.json({ modes })),
    http.get(`${base}/v1/business/top-apis`, () => HttpResponse.json([]))
  );

  renderWithProviders(<BusinessDashboard />);

  expect(await screen.findByText('Edge MCP:')).toHaveTextContent('Edge MCP: 0%');
  expect(screen.getByText('Proxy:')).toHaveTextContent('Proxy: 0%');
  expect(screen.queryByText(/NaN%/)).not.toBeInTheDocument();
});
