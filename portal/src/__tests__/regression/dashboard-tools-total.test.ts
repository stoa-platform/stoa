// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { dashboardService } from '../../services/dashboard';
import { server } from '../../test/mocks/server';

describe('regression/dashboard tool count', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it.each([
    {
      source: 'array length',
      data: [{ name: 'one' }, { name: 'two' }, { name: 'three' }],
      expected: 3,
    },
    {
      source: 'total_count',
      data: { tools: [{ name: 'one' }], total_count: 42 },
      expected: 42,
    },
  ])('uses the $source when dashboard stats are unavailable', async ({ data, expected }) => {
    let hasLimit: boolean | undefined;
    server.use(
      http.get('*/v1/dashboard/stats', () => new HttpResponse(null, { status: 503 })),
      http.get('*/mcp/v1/tools', ({ request }) => {
        hasLimit = new URL(request.url).searchParams.has('limit');
        return HttpResponse.json(data);
      }),
      http.get('*/subscriptions', () => HttpResponse.json({ subscriptions: [] })),
      http.get('*/v1/usage/me', () => HttpResponse.json({}))
    );

    const stats = await dashboardService.getStats();

    expect(stats.tools_available).toBe(expected);
    expect(hasLimit).toBe(false);
  });
});
