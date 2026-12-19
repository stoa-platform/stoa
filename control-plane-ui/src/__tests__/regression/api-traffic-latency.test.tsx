import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { ApiTrafficDashboard } from '../../pages/ApiTraffic/ApiTrafficDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const endpoint = `${config.api.baseUrl}/v1/proxy-backends`;

beforeEach(() => {
  server.listen({ onUnhandledRequest: 'error' });
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});
afterEach(() => {
  server.resetHandlers();
  server.close();
  vi.restoreAllMocks();
});

describe('regression/API traffic average latency', () => {
  it.each([
    { scenario: 'the only measurement is zero', latencies: [0], expected: '<1ms' },
    { scenario: 'the only measurement is null', latencies: [null], expected: '—' },
    { scenario: 'one of three samples is missing', latencies: [0, 40, null], expected: '20ms' },
    { scenario: 'all health checks fail', latencies: ['failed', 'failed'], expected: '—' },
  ])('shows $expected when $scenario', async ({ latencies, expected }) => {
    const items = latencies.map((_, index) => ({
      id: String(index),
      name: `backend-${index}`,
      auth_type: 'basic',
      status: 'active',
    }));
    const healthCheck = vi.fn((id: number) => {
      const latency = latencies[id];
      if (latency === 'failed') return new HttpResponse(null, { status: 503 });
      return HttpResponse.json({ healthy: true, latency_ms: latency });
    });
    server.use(
      http.get(endpoint, () => HttpResponse.json({ items, total: items.length })),
      http.get(`${endpoint}/:id/health`, ({ params }) => healthCheck(Number(params.id)))
    );

    renderWithProviders(<ApiTrafficDashboard />, { route: '/api-traffic' });

    const label = await screen.findByText('Avg Latency');
    expect(healthCheck).toHaveBeenCalledTimes(items.length);
    expect(within(label.parentElement!).getByText(expected)).toBeVisible();
  });
});
