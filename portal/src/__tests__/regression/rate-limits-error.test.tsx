// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { RateLimitsPage } from '../../pages/rate-limits/RateLimitsPage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

const rateLimitsUrl = '*/v1/portal/rate-limits';
const serverError = () => new HttpResponse(null, { status: 500 });

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/rate limits', () => {
  it('shows an alert on HTTP 500 and the empty state after a successful retry', async () => {
    const user = userEvent.setup();
    server.use(http.get(rateLimitsUrl, serverError));
    renderWithProviders(<RateLimitsPage />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to load rate limits.');
    expect(screen.queryByText('No active rate limits')).not.toBeInTheDocument();

    server.use(http.get(rateLimitsUrl, () => HttpResponse.json({ rate_limits: [], total: 0 })));
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));

    expect(await screen.findByText('No active rate limits')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps the empty state for HTTP 404', async () => {
    server.use(http.get(rateLimitsUrl, () => new HttpResponse(null, { status: 404 })));
    renderWithProviders(<RateLimitsPage />);

    expect(await screen.findByText('No active rate limits')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps previously loaded rate limits visible when a refresh fails', async () => {
    const rateLimit = {
      api_id: 'api-1',
      api_name: 'Maps API',
      subscription_id: 'sub-1',
      plan_name: 'Standard',
      period: 'minute',
      limit: 100,
      used: 25,
      remaining: 75,
      reset_at: '2026-01-01T10:00:00Z',
    };
    server.use(
      http.get(rateLimitsUrl, () => HttpResponse.json({ rate_limits: [rateLimit], total: 1 }))
    );
    const { queryClient, rerender } = renderWithProviders(<RateLimitsPage />);
    expect(await screen.findByText('Maps API')).toBeInTheDocument();

    server.use(http.get(rateLimitsUrl, serverError));
    await act(() => queryClient.refetchQueries({ queryKey: ['rate-limits'] }));
    rerender(<RateLimitsPage />);

    expect(screen.getByText('Maps API')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
