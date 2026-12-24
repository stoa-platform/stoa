// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '@/config';
import * as auth from '@/contexts/AuthContext';
import { useEvents } from '@/hooks/useEvents';
import { ErrorSnapshots } from '@/pages/ErrorSnapshots';
import { createAuthMock, renderWithProviders } from '@/test/helpers';
import { server } from '@/test/mocks/server';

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
});
