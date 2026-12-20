import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { RequestExplorerDashboard } from '../../pages/RequestExplorer/RequestExplorerDashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/CAB-2801', () => {
  it('updates the 24h Total Requests value when refreshed after a range change', async () => {
    const user = userEvent.setup();
    let totalRequests24h = '240';

    server.use(
      http.get(`${config.api.baseUrl}/v1/metrics/query`, ({ request }) => {
        const query = new URL(request.url).searchParams.get('query');
        const result =
          query === 'sum(increase(stoa_http_requests_total[24h]))'
            ? [{ metric: {}, value: [1, totalRequests24h] }]
            : [];

        return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result } });
      })
    );

    renderWithProviders(<RequestExplorerDashboard />);
    await user.click(screen.getByRole('button', { name: '24h' }));

    const totalRequests = within(screen.getByLabelText('Total Requests (24h)'));
    expect(await totalRequests.findByText('240')).toBeVisible();

    totalRequests24h = '241';
    await user.click(screen.getByRole('button', { name: 'Refresh' }));

    expect(await totalRequests.findByText('241')).toBeVisible();
  });
});

describe('regression/request-explorer-non-finite-requests', () => {
  it('skips non-finite request counts and preserves valid endpoints', async () => {
    server.use(
      http.get(`${config.api.baseUrl}/v1/metrics/query`, ({ request }) => {
        const query = new URL(request.url).searchParams.get('query');
        const result = query?.startsWith('topk(')
          ? [
              { metric: { method: 'GET', path: '/nan' }, value: [1, 'NaN'] },
              { metric: { method: 'GET', path: '/inf' }, value: [1, '+Inf'] },
              { metric: { method: 'GET', path: '/valid' }, value: [1, '42'] },
            ]
          : [];

        return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result } });
      })
    );

    renderWithProviders(<RequestExplorerDashboard />);
    const row = await screen.findByRole('row', { name: /\/valid GET 42/ });
    expect(row).toBeVisible();
    expect(screen.queryByText('/nan')).not.toBeInTheDocument();
    expect(screen.queryByText('/inf')).not.toBeInTheDocument();
  });
});
