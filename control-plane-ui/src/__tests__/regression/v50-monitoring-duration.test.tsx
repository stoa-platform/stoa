// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { APIMonitoring } from '../../pages/APIMonitoring';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const url = `${config.api.baseUrl}/v1/monitoring/transactions`;
const transaction = {
  id: 'txn-1',
  trace_id: 'trace-1',
  api_name: 'Orders API',
  method: 'GET',
  path: '/orders',
  status: 'success',
  status_code: 200,
  started_at: '2026-01-01T12:00:00Z',
};

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderTransaction(total_duration_ms?: number | null) {
  const transactions = [{ ...transaction, total_duration_ms }];
  server.use(
    http.get(url, () => HttpResponse.json({ transactions })),
    http.get(`${url}/stats`, () => HttpResponse.json(null))
  );
  renderWithProviders(<APIMonitoring />);
}

describe('regression/api-monitoring-duration', () => {
  it.each([
    [0, '0ms'],
    [undefined, '-'],
    [null, '-'],
    [1500, '1.50s'],
  ])('displays a transaction duration of %s as %s', async (duration, expected) => {
    renderTransaction(duration);
    const row = await screen.findByRole('row', { name: /Orders API/ });
    expect(within(row).getByRole('cell', { name: expected })).toBeInTheDocument();
  });

  it('displays zero span duration and offset in the waterfall', async () => {
    const spans = [
      { name: 'Route', service: 'gateway', status: 'success', duration_ms: 0, start_offset_ms: 0 },
    ];
    server.use(
      http.get(`${url}/${transaction.id}`, () =>
        HttpResponse.json({ ...transaction, total_duration_ms: 0, spans })
      )
    );
    renderTransaction(0);
    fireEvent.click(await screen.findByRole('button', { name: transaction.api_name }));
    const span = within(await screen.findByTestId('waterfall-row'));
    expect(span.getByText('0ms')).toBeInTheDocument();
    expect(span.getByTitle('Route: 0ms (offset: 0ms)')).toBeInTheDocument();
  });
});
