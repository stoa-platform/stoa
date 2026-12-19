// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { APIMonitoring } from '../../pages/APIMonitoring';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const latencies = { avg_latency_ms: 0, p95_latency_ms: 0, p99_latency_ms: 0 };
const url = `${config.api.baseUrl}/v1/monitoring/transactions`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/api-monitoring-zero-requests', () => {
  it.each([
    [0, 0, '—'],
    [0, 10, '0.0%'],
    [9, 10, '90.0%'],
  ])('shows %i/%i as %s', async (success_count, total_requests, expected) => {
    const error_count = total_requests - success_count;
    const counts = { success_count, total_requests, error_count, timeout_count: 0 };
    const stats = { ...counts, ...latencies, requests_per_minute: 0 };
    server.use(
      http.get(url, () => HttpResponse.json({ transactions: [] })),
      http.get(`${url}/stats`, () => HttpResponse.json(stats))
    );

    renderWithProviders(<APIMonitoring />);
    const label = await screen.findByText('Success Rate');
    expect(label.nextElementSibling?.textContent).toBe(expected);
  });
});
