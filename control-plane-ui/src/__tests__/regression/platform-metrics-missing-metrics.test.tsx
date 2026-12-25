// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: Platform Observability must tell "no data" apart from zero.
 *
 * Root cause: the PromQL queries fell back to `vector(0)` / `vector(1)`, so a platform without any
 * metric read as 100% available, with no MCP session and every user journey failed. Charts without
 * any sample kept saying "Loading...".
 *
 * Invariant: a missing source shows no value, a measured zero stays a zero.
 */
import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { QUERIES as OPERATIONS } from '../../pages/Operations/OperationsDashboard';
import { PlatformMetricsDashboard } from '../../pages/PlatformMetrics/PlatformMetricsDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const api = `${config.api.baseUrl}/v1`;
const CARDS = 21;
const CHARTS = 3;
const REQUESTS = ['stoa_http_requests_total', 'stoa_control_plane_http_requests_total'];

// A counter has no series before its first event. Next to a measured total, 0 is then the truth.
const ERRORS_OR_ZERO =
  /\(sum\(increase\(\w+\{status(?:_code)?=~"5\.\."\}\[\d+h\]\)\) or vector\(0\)\)/g;
const SERIES = /\b(?:up|(?:stoa|gateway|platform)_\w+)\b/g;

const down = () => HttpResponse.json({ detail: 'down' }, { status: 503 });
const vector = (value?: string) =>
  HttpResponse.json({
    status: 'success',
    data: { resultType: 'vector', result: value ? [{ metric: {}, value: [1, value] }] : [] },
  });

/** Prometheus with only these series, all at zero: a side of `or` has a value once it has them all. */
const prometheusWith = (series: string[]) => (query: string) =>
  query
    .replace(ERRORS_OR_ZERO, '0')
    .split(' or ')
    .some((side) => (side.match(SERIES) ?? []).every((name) => series.includes(name)))
    ? vector('0')
    : vector();

function renderPage(answer: (query: string) => Response) {
  const queries = new Set<string>();
  server.use(
    http.get(`${api}/metrics/query`, ({ request }) => {
      const query = new URL(request.url).searchParams.get('query') ?? '';
      queries.add(query);
      return answer(query);
    }),
    http.get(`${api}/metrics/query_range`, () => (answer === down ? down() : vector())),
    http.get(`${api}/business/top-apis`, () => HttpResponse.json([]))
  );
  renderWithProviders(<PlatformMetricsDashboard />);
  return queries;
}

const card = (label: string) => within(screen.getByText(label).parentElement!);
/** The page sends more than 40 requests, which takes a while on a slow runner. */
const eventually = (check: () => void) => waitFor(check, { timeout: 3000 });

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/platform-metrics-missing-metrics', () => {
  it('shows no figure when Prometheus has no series', async () => {
    renderPage(prometheusWith([]));

    await eventually(() => expect(screen.getAllByText('--')).toHaveLength(CARDS));
    await eventually(() => expect(screen.getAllByText('No data')).toHaveLength(CHARTS));
    expect(screen.queryByText('Loading...')).toBeNull();
  });

  it('says that the metrics are unavailable when Prometheus fails', async () => {
    renderPage(down);

    await eventually(() => expect(screen.getAllByText('Unavailable')).toHaveLength(CARDS));
    await eventually(() => expect(screen.getAllByText('Metrics unavailable')).toHaveLength(CHARTS));
  });

  it('counts an event that never happened as zero once its source is measured', async () => {
    renderPage(prometheusWith(REQUESTS));

    for (const label of [
      'Tool Calls / h',
      'Discovery Failures / h',
      'Adapter Ops / h',
      'Adapter Errors / h',
      'Circuit Breakers Open',
    ]) {
      await eventually(() => expect(card(label).getByText('0')).toBeVisible());
    }
    for (const label of ['MCP Sessions Active', 'Tool P95 Latency', 'STOA Score', 'Auth Flow']) {
      await eventually(() => expect(card(label).getByText('--')).toBeVisible());
    }
  });

  it.each([
    ['Tool Calls / h', REQUESTS[1]],
    ['Discovery Failures / h', REQUESTS[1]],
    ['Circuit Breakers Open', REQUESTS[1]],
    ['Adapter Ops / h', REQUESTS[0]],
    ['Adapter Errors / h', REQUESTS[0]],
  ])('leaves %s unknown when only %s is measured', async (label, other) => {
    renderPage(prometheusWith([other]));

    await eventually(() => expect(card(label).getByText('--')).toBeVisible());
  });

  it('keeps a measured zero as zero', async () => {
    renderPage(() => vector('0'));

    await eventually(() =>
      expect(screen.getAllByText(/^(0|0\.0+%|0\.0\/100|<1 ms|FAIL)$/)).toHaveLength(CARDS)
    );
  });

  it('computes availability and error budget like the Operations page', async () => {
    const queries = renderPage(prometheusWith([]));

    await eventually(() => expect(queries.size).toBe(CARDS));
    expect([...queries]).toEqual(
      expect.arrayContaining([OPERATIONS.availability, OPERATIONS.errorBudget])
    );
  });
});
