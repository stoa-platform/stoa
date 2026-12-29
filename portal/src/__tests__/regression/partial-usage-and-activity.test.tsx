// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { DashboardStats } from '../../components/dashboard/DashboardStats';
import { HomePage } from '../../pages/Home';
import { UsagePage } from '../../pages/usage/UsagePage';
import { dashboardService } from '../../services/dashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const mockAuth = vi.fn();
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => mockAuth() }));

const failed = () => new HttpResponse(null, { status: 503 });
const period = { total_calls: 3, success_rate: 100, avg_latency_ms: 5, error_count: 0 };
const usage = (extra = {}) => ({
  today: period,
  this_week: period,
  this_month: period,
  top_tools: [],
  daily_calls: [],
  ...extra,
});

describe('regression/partial usage and unavailable activity', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    mockAuth.mockReturnValue(createAuthMock('viewer'));
    server.use(
      http.get('*/v1/usage/me/subscriptions', () => HttpResponse.json([])),
      http.get('*', () => HttpResponse.json({}))
    );
  });
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('shows an unavailable activity, not an empty one, and recovers on retry', async () => {
    server.use(
      http.get('*/v1/dashboard/activity', failed),
      http.get('*/v1/usage/me/calls', failed)
    );
    renderWithProviders(<HomePage />);

    expect(await screen.findByText('Recent activity is unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No recent activity')).not.toBeInTheDocument();

    server.use(http.get('*/v1/dashboard/activity', () => HttpResponse.json({ activity: [] })));
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('No recent activity')).toBeInTheDocument();
  });

  it('keeps the recent calls as a fallback for the activity', async () => {
    const call = { id: 'c1', tool_id: 'weather', timestamp: '', status: 'success', latency_ms: 5 };
    server.use(
      http.get('*/v1/dashboard/activity', failed),
      http.get('*/v1/usage/me/calls', () => HttpResponse.json({ calls: [call] }))
    );

    expect(await dashboardService.getRecentActivity()).toMatchObject([
      { title: 'API call to weather', description: 'Completed in 5ms' },
    ]);
  });

  it.each([
    { included: false, shown: true },
    { included: true, shown: false },
    { included: undefined, shown: false },
  ])('usage page: notice shown=$shown when included=$included', async ({ included, shown }) => {
    server.use(
      http.get('*/v1/usage/me', () => HttpResponse.json(usage({ rest_calls_included: included })))
    );
    renderWithProviders(<UsagePage />);

    expect(await screen.findByText('100.0%')).toBeInTheDocument();
    expect(screen.queryAllByTestId('usage-partial')).toHaveLength(shown ? 1 : 0);
  });

  it('dashboard: says that the calls of the week are partial', async () => {
    server.use(
      http.get('*/v1/dashboard/stats', failed),
      http.get('*/v1/usage/me', () => HttpResponse.json(usage({ rest_calls_included: false })))
    );
    renderWithProviders(<DashboardStats stats={await dashboardService.getStats()} />);

    expect(screen.getByText(/This week, MCP calls only/)).toBeInTheDocument();
  });
});
