import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { PlatformDashboard } from '../../pages/Dashboard/PlatformDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('cpi-admin'),
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/CAB-2885', () => {
  it('replaces sample requests with live metrics after Refresh', async () => {
    const user = userEvent.setup();
    const apiBase = config.api.baseUrl;
    const requestsQuery = vi
      .fn<() => Response>(() =>
        HttpResponse.json({
          status: 'success',
          data: { resultType: 'vector', result: [{ metric: {}, value: [1_760_000_000, '437'] }] },
        })
      )
      .mockImplementationOnce(() => HttpResponse.json({ status: 'error' }, { status: 503 }));

    server.use(
      http.get(`${apiBase}/v1/metrics/query`, ({ request }) => {
        const query = new URL(request.url).searchParams.get('query');
        if (query === 'sum(increase(stoa_mcp_tools_calls_total[24h]))') {
          return requestsQuery();
        }
        return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result: [] } });
      }),
      http.get(`${apiBase}/v1/metrics/query_range`, () =>
        HttpResponse.json({ status: 'success', data: { resultType: 'matrix', result: [] } })
      ),
      http.get(`${apiBase}/v1/admin/gateways/health-summary`, () =>
        HttpResponse.json({
          online: 3,
          offline: 1,
          degraded: 0,
          maintenance: 0,
          total_gateways: 4,
          health_percentage: 75,
        })
      ),
      http.get(`${apiBase}/v1/admin/gateways`, () =>
        HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20 })
      )
    );

    renderWithProviders(<PlatformDashboard />);

    const banner = /sample data — connect prometheus/i;
    const requestsCard = () => within(screen.getByLabelText('Requests (24h)'));
    expect(await screen.findByText(banner)).toBeVisible();
    expect(within(await screen.findByLabelText('Requests (24h)')).getByText('12.8K')).toBeVisible();
    expect(await within(screen.getByLabelText('Gateways')).findByText('3/4')).toBeVisible();
    expect(requestsQuery).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: 'Refresh' }));

    await waitFor(() => {
      expect(requestsQuery).toHaveBeenCalledTimes(2);
      expect(requestsCard().getByText('437')).toBeVisible();
    });
    expect(requestsCard().queryByText('12.8K')).not.toBeInTheDocument();
    expect(screen.queryByText(banner)).not.toBeInTheDocument();
  });
});
