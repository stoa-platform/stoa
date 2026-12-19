// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import i18n from '../../i18n';
import { UsagePage } from '../../pages/usage/UsagePage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

const usageUrl = `${config.api.baseUrl}/v1/usage/me`;
const callsUrl = `${usageUrl}/calls`;
const subscriptionsUrl = `${usageUrl}/subscriptions`;
const call = {
  id: 'call-1',
  timestamp: '2026-01-01T10:00:00Z',
  tool_id: 'weather',
  tool_name: 'Weather lookup',
  status: 'success',
  latency_ms: 100,
};

const serverError = () => new HttpResponse(null, { status: 500 });

beforeAll(() => {
  i18n.addResourceBundle('en', 'usage', { refresh: 'Refresh' });
  server.listen({ onUnhandledRequest: 'error' });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

beforeEach(() => {
  server.use(
    http.get(usageUrl, () =>
      HttpResponse.json({
        today: { total_calls: 42, success_rate: 100, avg_latency_ms: 100, error_count: 0 },
        daily_calls: [],
        top_tools: [],
      })
    ),
    http.get(subscriptionsUrl, () =>
      HttpResponse.json([
        {
          id: 'sub-1',
          tool_id: 'maps',
          tool_name: 'Maps',
          status: 'active',
          created_at: '2026-01-01T00:00:00Z',
          call_count_total: 12,
        },
      ])
    ),
    http.get(callsUrl, () => HttpResponse.json({ calls: [call], total: 1, limit: 20, offset: 0 }))
  );
});

describe('regression/usage calls', () => {
  it('shows a local alert and keeps stats and subscriptions visible when calls fail', async () => {
    server.use(http.get(callsUrl, serverError));
    renderWithProviders(<UsagePage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load recent calls');
    expect(screen.queryByText('No calls found')).not.toBeInTheDocument();
    expect(await screen.findByText('42')).toBeInTheDocument();
    expect(await screen.findByText('Maps')).toBeInTheDocument();
  });

  it('shows the empty state when the calls request succeeds with no results', async () => {
    server.use(
      http.get(callsUrl, () => HttpResponse.json({ calls: [], total: 0, limit: 20, offset: 0 }))
    );
    renderWithProviders(<UsagePage />);

    expect(await screen.findByText('No calls found')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('replaces the alert with recent calls after a successful retry', async () => {
    const user = userEvent.setup();
    server.use(http.get(callsUrl, serverError, { once: true }));
    renderWithProviders(<UsagePage />);

    const alert = await screen.findByRole('alert');
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));

    expect(await screen.findByRole('row', { name: /Weather lookup/ })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps previously loaded calls visible when a refresh fails', async () => {
    const user = userEvent.setup();
    const { queryClient } = renderWithProviders(<UsagePage />);
    await screen.findByRole('row', { name: /Weather lookup/ });

    server.use(http.get(callsUrl, serverError));
    await user.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() =>
      expect(queryClient.getQueryState(['usage', 'calls'])?.status).toBe('error')
    );

    expect(screen.getByRole('row', { name: /Weather lookup/ })).toBeInTheDocument();
  });
});

describe('regression/usage subscriptions', () => {
  it('shows a local alert on initial failure and loads subscriptions on retry', async () => {
    const user = userEvent.setup();
    server.use(http.get(subscriptionsUrl, serverError, { once: true }));
    renderWithProviders(<UsagePage />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to load subscriptions');
    expect(screen.queryByText('No active subscriptions')).not.toBeInTheDocument();
    expect(await screen.findByText('42')).toBeInTheDocument();
    expect(await screen.findByRole('row', { name: /Weather lookup/ })).toBeInTheDocument();

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Maps')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows the empty state when the subscriptions request succeeds with no results', async () => {
    server.use(http.get(subscriptionsUrl, () => HttpResponse.json([])));
    renderWithProviders(<UsagePage />);

    expect(await screen.findByText('No active subscriptions')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps previously loaded subscriptions visible when a refresh fails', async () => {
    const user = userEvent.setup();
    const { queryClient } = renderWithProviders(<UsagePage />);
    await screen.findByText('Maps');

    server.use(http.get(subscriptionsUrl, serverError));
    await user.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() =>
      expect(queryClient.getQueryState(['usage', 'subscriptions'])?.status).toBe('error')
    );

    expect(screen.getByText('Maps')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
