// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { UsagePage } from '../../pages/usage/UsagePage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

const usageUrl = `${config.api.baseUrl}/v1/usage/me`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

beforeEach(() => {
  server.use(
    http.get(usageUrl, () =>
      HttpResponse.json({
        today: { total_calls: 1, success_rate: 0, avg_latency_ms: 100, error_count: 1 },
        daily_calls: [],
        top_tools: [],
      })
    ),
    http.get(`${usageUrl}/calls`, () => HttpResponse.json({ calls: [], total: 0 })),
    http.get(`${usageUrl}/subscriptions`, () => HttpResponse.json([]))
  );
});

describe('regression/usage-success-trend', () => {
  it('displays a zero success rate without a hardcoded trend badge', async () => {
    renderWithProviders(<UsagePage />);

    expect(await screen.findByText('0.0%')).toBeInTheDocument();
    expect(screen.queryByText(/2\.3%/)).not.toBeInTheDocument();
  });
});
