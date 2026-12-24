import { renderHook, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { usePrometheusRange } from '../../hooks/usePrometheus';
import { DriftDetection } from '../../pages/DriftDetection';
import GatewayStatus from '../../pages/GatewayStatus';
import { createAuthMock, mockGatewayInstance, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const api = `${config.api.baseUrl}/v1`;
const online = mockGatewayInstance({ id: 'gw-1', status: 'online', gateway_type: 'stoa_edge_mcp' });
const noDrift = { synced: 3, pending: 0, syncing: 0, drifted: 0, error: 0, deleting: 0, total: 3 };

function page(items: unknown[]) {
  return HttpResponse.json({ items, total: items.length, page: 1, page_size: 100 });
}

function prometheus(result: unknown[]) {
  return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result } });
}

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn() }),
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  server.use(
    http.get(`${api}/admin/gateways`, () => page([online])),
    http.get(`${api}/admin/gateways/health-summary`, () => HttpResponse.json({ online: 1 })),
    http.get(`${api}/admin/deployments`, () => page([])),
    http.get(`${api}/admin/deployments/status`, () => HttpResponse.json(noDrift))
  );
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

function card(label: string) {
  return within(screen.getByText(label).parentElement!);
}

describe('drift page', () => {
  it('shows a real zero when the summary has no drift', async () => {
    renderWithProviders(<DriftDetection />);
    expect(await screen.findByText('All systems healthy')).toBeVisible();
    expect(card('Drifted Deployments').getByText('0')).toBeVisible();
  });

  it('never reports a healthy platform when the drift summary fails', async () => {
    server.use(
      http.get(`${api}/admin/deployments/status`, () => new HttpResponse(null, { status: 503 }))
    );
    renderWithProviders(<DriftDetection />);
    expect(await screen.findByTestId('drift-incomplete')).toBeVisible();
    expect(screen.queryByText('All systems healthy')).not.toBeInTheDocument();
    expect(screen.queryByText('No deployment drift detected')).not.toBeInTheDocument();
    expect(card('Drifted Deployments').getByText('—')).toBeVisible();
    expect(card('Total Gateways').getByText('1')).toBeVisible();
  });

  it('does not claim that no gateway is registered when the list fails', async () => {
    server.use(http.get(`${api}/admin/gateways`, () => new HttpResponse(null, { status: 503 })));
    renderWithProviders(<DriftDetection />);
    expect(await screen.findByText('Gateway list unavailable')).toBeVisible();
    expect(card('Total Gateways').getByText('—')).toBeVisible();
    expect(screen.queryByText('No gateways registered')).not.toBeInTheDocument();
  });
});

describe('gateway overview', () => {
  it('has no availability without traffic, and asks for a real zero without errors', async () => {
    const queries: string[] = [];
    server.use(
      http.get(`${api}/metrics/query`, ({ request }) => {
        queries.push(new URL(request.url).searchParams.get('query') ?? '');
        return prometheus([]);
      })
    );
    renderWithProviders(<GatewayStatus />, { route: '/gateway' });

    const gateway = await screen.findByTestId('gateway-card-gw-1');
    await waitFor(() => expect(within(gateway).getAllByText('Unavailable')).toHaveLength(3));
    expect(queries.join('\n')).not.toContain('vector(1)');
    // Only the error series may default to zero, never the traffic it is divided by
    const ratios = queries.filter((query) => query.includes('vector(0)'));
    expect(ratios).toHaveLength(2);
    for (const query of ratios) expect(query.split(' / ')[1]).not.toContain('vector');
  });
});

describe('usePrometheusRange', () => {
  it('drops samples without a value and keeps real zeros', async () => {
    server.use(
      http.get(`${api}/metrics/query_range`, () =>
        prometheus([
          {
            metric: {},
            values: [
              [1, 'NaN'],
              [2, '0'],
              [3, '1.5'],
            ],
          },
        ])
      )
    );
    const { result } = renderHook(() => usePrometheusRange('up', 60, '15s', 0));
    await waitFor(() =>
      expect(result.current.data).toEqual([
        { timestamp: 2, value: 0 },
        { timestamp: 3, value: 1.5 },
      ])
    );
  });
});
