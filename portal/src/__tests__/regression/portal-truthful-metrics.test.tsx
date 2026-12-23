// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { DashboardStats } from '../../components/dashboard/DashboardStats';
import { SubscriptionCard } from '../../components/subscriptions/SubscriptionCard';
import { UsageStats } from '../../components/tools/UsageStats';
import { dashboardService } from '../../services/dashboard';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import type { APISubscription } from '../../types';

const failed = () => new HttpResponse(null, { status: 503 });

describe('regression/portal truthful metrics', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('reports null, not zero, for each source that failed', async () => {
    server.use(
      http.get('*/v1/dashboard/stats', failed),
      http.get('*/mcp/v1/tools', failed),
      http.get('*/subscriptions', failed),
      http.get('*/v1/usage/me', failed)
    );

    expect(await dashboardService.getStats()).toEqual({
      tools_available: null,
      active_subscriptions: null,
      api_calls_this_week: null,
    });
  });

  it('keeps a real zero returned by each source', async () => {
    server.use(
      http.get('*/v1/dashboard/stats', failed),
      http.get('*/mcp/v1/tools', () => HttpResponse.json([])),
      http.get('*/subscriptions', () => HttpResponse.json({ subscriptions: [] })),
      http.get('*/v1/usage/me', () => HttpResponse.json({ this_week: { total_calls: 0 } }))
    );

    expect(await dashboardService.getStats()).toEqual({
      tools_available: 0,
      active_subscriptions: 0,
      api_calls_this_week: 0,
    });
  });

  it('shows a dash for an unknown metric and 0 for a real zero', () => {
    renderWithProviders(
      <DashboardStats
        stats={{ tools_available: null, active_subscriptions: 0, api_calls_this_week: 7 }}
      />
    );

    expect(screen.getByText('Tools Available').previousElementSibling).toHaveTextContent('—');
    expect(screen.getByText('Active Subscriptions').previousElementSibling).toHaveTextContent('0');
    expect(screen.getByText('API Calls').previousElementSibling).toHaveTextContent('7');
  });

  it('never draws a daily chart, since no daily data is provided', () => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 12 }} />);

    expect(screen.queryByText('Daily usage (last 7 days)')).not.toBeInTheDocument();
    expect(screen.queryByTitle(/^Day \d+$/)).not.toBeInTheDocument();
  });

  it('separates missing usage statistics from a month without calls', () => {
    const { unmount } = renderWithProviders(<UsageStats />);
    expect(screen.getByText('Usage statistics unavailable')).toBeInTheDocument();
    unmount();

    renderWithProviders(<UsageStats stats={{ callsThisMonth: 0 }} />);
    expect(screen.getByText('No usage data available yet')).toBeInTheDocument();
  });

  it.each([
    { callsToday: undefined, expected: '—' },
    { callsToday: 0, expected: '0' },
  ])('shows $expected on a subscription when callsToday is $callsToday', (row) => {
    const usage = { callsToday: row.callsToday, callsThisMonth: 1, dailyLimit: 10 };
    const subscription = {
      id: 'sub-1',
      applicationId: 'app-1',
      apiId: 'api-1',
      status: 'active',
      createdAt: '2026-01-15T10:00:00Z',
      usage,
    } as unknown as APISubscription;
    renderWithProviders(<SubscriptionCard subscription={subscription} />);

    expect(screen.getByText('Usage Today').parentElement?.nextElementSibling).toHaveTextContent(
      `${row.expected}/ 10 limit`
    );
  });
});
