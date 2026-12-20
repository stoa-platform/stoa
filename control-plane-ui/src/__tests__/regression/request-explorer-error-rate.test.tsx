// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it } from 'vitest';
import { config } from '../../config';
import { RequestExplorerDashboard } from '../../pages/RequestExplorer/RequestExplorerDashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it('distinguishes invalid endpoint error counts from zero and missing counts', async () => {
  const sample = (path: string, count: string) => ({
    metric: { method: 'GET', path },
    value: [1, count],
  });
  const errors = { '/nan': 'NaN', '/inf': '+Inf', '/zero': '0', '/valid': '2' };
  server.use(
    http.get(`${config.api.baseUrl}/v1/metrics/query`, ({ request }) => {
      const query = new URL(request.url).searchParams.get('query');
      const result = query?.startsWith('topk(')
        ? [...Object.keys(errors), '/missing'].map((path) => sample(path, '100'))
        : query?.startsWith('sum by (path, method)')
          ? Object.entries(errors).map(([path, count]) => sample(path, count))
          : [];
      return HttpResponse.json({ status: 'success', data: { resultType: 'vector', result } });
    })
  );

  renderWithProviders(<RequestExplorerDashboard />);
  expect(await screen.findByText('2.00%')).toHaveClass('text-yellow-600');
  for (const name of [/\/nan/, /\/inf/]) {
    const rate = within(screen.getByRole('row', { name })).getByText('--');
    expect(rate.className).not.toMatch(/text-(green|yellow|red)-/);
  }
  for (const name of [/\/zero/, /\/missing/]) {
    const rate = within(screen.getByRole('row', { name })).getByText('0.00%');
    expect(rate).toHaveClass('text-green-600');
  }
});
