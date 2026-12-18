// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { NotificationsPage } from '../../pages/notifications/NotificationsPage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

const notificationsUrl = '*/v1/portal/notifications';
const unavailable = http.get(notificationsUrl, () => new HttpResponse(null, { status: 503 }));

describe('regression/notifications load', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('shows an error when notifications return 503', async () => {
    server.use(unavailable);
    renderWithProviders(<NotificationsPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load notifications');
    expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled();
    expect(screen.queryByText('All caught up')).not.toBeInTheDocument();
    expect(screen.queryByText('No notifications yet')).not.toBeInTheDocument();
  });

  it('retries notification loading successfully', async () => {
    const user = userEvent.setup();
    server.use(unavailable);
    renderWithProviders(<NotificationsPage />);

    const retry = await screen.findByRole('button', { name: 'Retry' });
    server.use(
      http.get(notificationsUrl, () =>
        HttpResponse.json({
          notifications: [
            {
              id: 'n1',
              type: 'api_update',
              title: 'Orders API updated',
              message: 'Version 2 is available.',
              read: false,
              created_at: '2026-02-25T10:00:00Z',
            },
          ],
          total: 1,
          unread_count: 1,
        })
      )
    );
    await user.click(retry);

    expect(await screen.findByText('Orders API updated')).toBeInTheDocument();
    expect(screen.getByText('1 unread')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows the empty state for an empty successful response', async () => {
    server.use(
      http.get(notificationsUrl, () =>
        HttpResponse.json({ notifications: [], total: 0, unread_count: 0 })
      )
    );
    renderWithProviders(<NotificationsPage />);

    expect(await screen.findByText('No notifications yet')).toBeInTheDocument();
    expect(screen.getByText('All caught up')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps the empty fallback when the endpoint returns 404', async () => {
    server.use(http.get(notificationsUrl, () => new HttpResponse(null, { status: 404 })));
    renderWithProviders(<NotificationsPage />);

    expect(await screen.findByText('No notifications yet')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows an error when the network request fails', async () => {
    server.use(http.get(notificationsUrl, () => HttpResponse.error()));
    renderWithProviders(<NotificationsPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load notifications');
    expect(screen.queryByText('No notifications yet')).not.toBeInTheDocument();
  });
});
