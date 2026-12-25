import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it } from 'vitest';
import { config } from '../../config';
import { MySubscriptions } from '../../pages/AITools/MySubscriptions';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

// The page read toolName, usageCount and subscribedAt, which the API never returns
it('shows server subscriptions as the API returns them', async () => {
  server.use(
    http.get(`${config.api.baseUrl}/v1/mcp/subscriptions`, () =>
      HttpResponse.json({
        items: [
          {
            id: 'sub-1',
            server_id: 'server-1',
            server: { id: 'server-1', name: 'orders', display_name: 'Orders server' },
            status: 'expired',
            usage_count: 0,
            created_at: '2026-01-15T12:00:00Z',
          },
        ],
        total: 1,
      })
    )
  );
  renderWithProviders(<MySubscriptions />);
  expect(await screen.findByText('Orders server')).toBeVisible();
  expect(screen.getByText('0 calls')).toBeVisible();
  expect(screen.getByText('expired')).toBeVisible();
  expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Unsubscribe/ })).not.toBeInTheDocument();
});
