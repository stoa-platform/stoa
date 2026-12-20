// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../config';
import * as auth from '../contexts/AuthContext';
import { useEvents } from '../hooks/useEvents';
import { UsageDashboard } from '../pages/AITools/UsageDashboard';
import { APIMonitoring } from '../pages/APIMonitoring';
import { ErrorSnapshots } from '../pages/ErrorSnapshots';
import { createAuthMock, renderWithProviders } from '../test/helpers';
import { server } from '../test/mocks/server';

const base = `${config.api.baseUrl}/v1`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/CAB-3098', () => {
  it.each([true, false])('reports dropped events only in development (DEV=%s)', async (dev) => {
    vi.stubEnv('DEV', dev);
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const onEvent = vi.fn();
    const valid = { type: 'api-created', payload: { name: 'sample' } };
    const messages = [
      JSON.stringify({ unexpected: 'sample' }),
      JSON.stringify({ type: 'sample-unknown' }),
      'invalid-json',
      JSON.stringify(valid),
    ];
    server.use(
      http.get(`${base}/events/stream/sample`, () =>
        HttpResponse.text(messages.map((data) => `data: ${data}\n\n`).join(''), {
          headers: { 'Content-Type': 'text/event-stream' },
        })
      )
    );

    function Listener() {
      useEvents({ tenantId: 'sample', onEvent });
      return null;
    }

    renderWithProviders(<Listener />);
    await waitFor(() => expect(onEvent.mock.calls).toEqual([[valid]]));
    expect(warn.mock.calls).toEqual(
      dev ? [['SSE: dropped event with unexpected shape'], ['SSE: dropped unknown event type']] : []
    );
    expect(error.mock.calls).toEqual(dev ? [['Failed to parse event']] : []);
  });

  it('keeps usage totals when history fails', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(
      http.get(`${base}/usage/me`, () =>
        HttpResponse.json({
          period: 'week',
          startDate: '2026-01-01',
          endDate: '2026-01-08',
          totalCalls: 123,
          successRate: 1,
          avgLatencyMs: 42,
          totalCostUnits: 0,
          toolBreakdown: [],
        })
      ),
      http.get(`${base}/usage/history`, () =>
        HttpResponse.json({ detail: 'Sample history error' }, { status: 503 })
      )
    );

    renderWithProviders(<UsageDashboard />);
    expect(await screen.findByText('123')).toBeInTheDocument();
    expect(error.mock.calls).toEqual([['Failed to load usage history']]);
  });

  it('keeps snapshot stats when the list and filters fail independently', async () => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('viewer'));
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const url = `${base}/snapshots`;
    server.use(
      http.get(url, () => HttpResponse.json({ detail: 'Sample list error' }, { status: 500 })),
      http.get(`${url}/filters`, () =>
        HttpResponse.json({ detail: 'Sample filter error' }, { status: 503 })
      ),
      http.get(`${url}/stats`, () =>
        HttpResponse.json({
          total: 17,
          by_trigger: { '5xx': 17 },
          by_status_code: { 500: 17 },
          resolution_stats: { unresolved: 12, investigating: 0, resolved: 5, ignored: 0 },
          period: { start: null, end: null },
        })
      )
    );

    renderWithProviders(<ErrorSnapshots />);
    expect(await screen.findByText('12 unresolved')).toBeInTheDocument();
    expect(error.mock.calls).toEqual([
      ['Failed to load error snapshots'],
      ['Failed to load error snapshot filters'],
    ]);
  });

  it('keeps the transaction row when its details fail', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const url = `${base}/monitoring/transactions`;
    const transaction = {
      id: 'sample',
      trace_id: 'sample-trace',
      api_name: 'Sample API',
      method: 'GET',
      path: '/sample',
      status: 'success',
      status_code: 200,
      started_at: '2026-01-01T12:00:00Z',
    };
    server.use(
      http.get(url, () => HttpResponse.json({ transactions: [transaction] })),
      http.get(`${url}/stats`, () => HttpResponse.json(null)),
      http.get(`${url}/sample`, () =>
        HttpResponse.json({ detail: 'Sample detail error' }, { status: 404 })
      )
    );

    renderWithProviders(<APIMonitoring />);
    fireEvent.click(await screen.findByRole('button', { name: transaction.api_name }));
    expect(await screen.findByText('Transaction not found')).toBeInTheDocument();
    expect(screen.getByText(transaction.api_name, { selector: 'button' })).toBeInTheDocument();
    expect(error.mock.calls).toEqual([['Failed to fetch transaction detail']]);
  });
});
