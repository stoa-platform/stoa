import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { config } from '../../config';
import { UsageDashboard } from '../../pages/AITools/UsageDashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const url = `${config.api.baseUrl}/v1/usage/me`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

// The API has no /v1/usage/history route: a failed summary was hidden behind "No usage data yet"
it('reports a failed usage request', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  server.use(http.get(url, () => new HttpResponse(null, { status: 503 })));
  renderWithProviders(<UsageDashboard />);
  expect(await screen.findByText(/503|failed|unavailable/i)).toBeVisible();
});
