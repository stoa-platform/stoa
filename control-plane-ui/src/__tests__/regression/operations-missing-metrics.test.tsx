// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: the Operations page must tell "no data" apart from zero.
 *
 * Root cause: the PromQL queries fell back to `vector(0)` / `vector(1)`, so a platform without any
 * metric read as 100% available, and a platform status that failed to load read as "0% Healthy".
 *
 * Invariant: a missing source shows no value, a measured zero stays a zero.
 */
import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { OperationsDashboard, QUERIES } from '../../pages/Operations/OperationsDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const base = `${config.api.baseUrl}/v1`;

// A counter has no series before its first event. Next to a measured total, 0 is then the truth.
const ERRORS_OR_ZERO =
  /\(sum\(increase\(\w+\{status(?:_code)?=~"5\.\."\}\[\d+h\]\)\) or vector\(0\)\)/g;

const metric = (value?: string) =>
  HttpResponse.json({
    status: 'success',
    data: { resultType: 'vector', result: value ? [{ metric: {}, value: [1, value] }] : [] },
  });

function renderPage(value: string | undefined, platformStatus: () => Response) {
  server.use(
    http.get(`${base}/metrics/query`, () => metric(value)),
    http.get(`${base}/metrics/query_range`, () => metric()),
    http.get(`${base}/platform/status`, platformStatus)
  );
  renderWithProviders(<OperationsDashboard />);
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/operations-missing-metrics', () => {
  it.each(Object.entries(QUERIES))('%s never makes up a missing series', (_name, query) => {
    expect(query.replace(ERRORS_OR_ZERO, '0')).not.toContain('vector(');
  });

  it.each([
    ['availability', 2],
    ['errorRate', 2],
    ['errorBudget', 1],
  ] as const)('%s reads each absent 5xx counter as zero errors', (name, counters) => {
    expect(QUERIES[name].match(ERRORS_OR_ZERO)).toHaveLength(counters);
  });

  it('reads an absent tool call counter as zero only when the Gateway is measured', () => {
    expect(QUERIES.mcpToolCalls).toMatch(
      / or 0 \* sum\(increase\(stoa_http_requests_total\[1h\]\)\)$/
    );
  });

  it('shows no figure when nothing is measured and the platform status fails', async () => {
    renderPage(undefined, () => HttpResponse.json({ detail: 'down' }, { status: 503 }));

    expect(await screen.findAllByText('--')).toHaveLength(Object.keys(QUERIES).length);
    expect(screen.getByRole('heading', { name: 'Infrastructure Sync', level: 3 })).toBeVisible();
    expect(screen.getByText('Recent deployments unavailable')).toBeVisible();
    expect(screen.queryByText('No recent deployments')).toBeNull();
    expect(document.body).not.toHaveTextContent(/\d%/);
  });

  it('keeps a measured zero as zero', async () => {
    const component = { name: 'stoa-gateway', sync_status: 'Synced', health_status: 'Degraded' };
    renderPage('0', () =>
      HttpResponse.json({ gitops: { status: 'degraded', components: [component] }, events: [] })
    );

    expect(await screen.findAllByText('0.00%')).toHaveLength(2);
    expect(await screen.findAllByText('0')).toHaveLength(3);
    expect(screen.getByText('Infrastructure Sync — 0% Healthy')).toBeVisible();
    expect(screen.getByText('No recent deployments')).toBeVisible();
    expect(screen.queryByText('--')).toBeNull();
  });
});
