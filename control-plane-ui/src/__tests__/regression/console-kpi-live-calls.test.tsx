import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { CallFlowDashboard } from '../../pages/CallFlow/CallFlowDashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const api = `${config.api.baseUrl}/v1`;
const unavailable = () => new HttpResponse(null, { status: 503 });

/** Answers each instant query with the value of the first matching rule, or no series. */
function mockPrometheus(answer: (query: string) => number | 'fail' | undefined) {
  server.use(
    http.get(`${api}/metrics/query`, ({ request }) => {
      const value = answer(new URL(request.url).searchParams.get('query') ?? '');
      if (value === 'fail') return unavailable();
      const result = value === undefined ? [] : [{ metric: {}, value: [1, String(value)] }];
      return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result } });
    })
  );
}

const isTotal = (query: string) =>
  query.startsWith('sum(increase(stoa_http_requests_total') && !query.includes('status=');
const isErrors = (query: string) =>
  query.startsWith('sum(increase(stoa_http_requests_total') && query.includes('status=~"5.."');

async function card(label: string | RegExp) {
  return within((await screen.findByText(label)).closest<HTMLElement>('.rounded-lg')!);
}

beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  server.use(
    http.get(`${api}/metrics/query_range`, () =>
      HttpResponse.json({ status: 'success', data: { resultType: 'matrix', result: [] } })
    ),
    http.get(`${api}/monitoring/transactions`, () => HttpResponse.json({ transactions: [] }))
  );
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('live calls KPIs', () => {
  it('does not present the median or an average as the P99', async () => {
    mockPrometheus((query) => {
      if (isTotal(query)) return 200;
      if (query.includes('histogram_quantile(0.50')) return 0.12;
      if (query.includes('stoa_mcp_tool_duration_seconds')) return 0.3;
    });
    renderWithProviders(<CallFlowDashboard />);
    expect(await (await card(/^P50 Latency/)).findByText('120')).toBeVisible();
    const p99 = await card(/^P99 Latency/);
    expect(p99.getByText('—')).toBeVisible();
    expect(p99.getByText('Unavailable')).toBeVisible();
  });

  it('shows 100% when there is traffic and no error series', async () => {
    mockPrometheus((query) => (isTotal(query) ? 200 : undefined));
    renderWithProviders(<CallFlowDashboard />);
    expect(await (await card('Success Rate')).findByText('100.00%')).toBeVisible();
  });

  it('leaves the success rate unknown when the error query fails', async () => {
    mockPrometheus((query) => (isTotal(query) ? 200 : isErrors(query) ? 'fail' : undefined));
    renderWithProviders(<CallFlowDashboard />);
    expect(await (await card(/^Total Requests/)).findByText('200')).toBeVisible();
    await waitFor(async () => expect((await card('Success Rate')).getByText('—')).toBeVisible());
  });

  it('tells a failed trace request from an empty list', async () => {
    mockPrometheus(() => undefined);
    server.use(http.get(`${api}/monitoring/transactions`, unavailable));
    renderWithProviders(<CallFlowDashboard />);
    expect(await screen.findByText(/Live calls could not be loaded/)).toBeVisible();
  });
});
