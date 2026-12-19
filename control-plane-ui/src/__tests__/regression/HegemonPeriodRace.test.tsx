// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { HegemonDashboard } from '@/pages/HegemonDashboard';
import { apiService } from '@/services/api';
import { createAuthMock, renderWithProviders } from '@/test/helpers';

const server = setupServer();

describe('regression/HegemonDashboard period', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => vi.restoreAllMocks());

  it('keeps the latest period when requests resolve out of order', async () => {
    const user = userEvent.setup();
    let releaseWeek!: () => void;
    const week = new Promise<void>((resolve) => (releaseWeek = resolve));
    server.use(
      http.get('*/v1/traces', () => HttpResponse.json({ traces: [], total: 0 })),
      http.get('*/v1/traces/stats/ai-sessions', async ({ request }) => {
        const days = Number(new URL(request.url).searchParams.get('days'));
        if (days === 7) await week;
        return HttpResponse.json({ days, totals: { sessions: days * 10 }, workers: [], daily: [] });
      })
    );
    const stats = vi.spyOn(apiService, 'getAiSessionStats');
    const traces = vi.spyOn(apiService, 'getTraces');
    renderWithProviders(<HegemonDashboard />);
    expect(stats).toHaveBeenCalledWith(7);
    await user.selectOptions(screen.getByLabelText('Period in days'), '30');
    expect(await screen.findByText('300')).toBeInTheDocument();

    await act(async () => {
      releaseWeek();
      await Promise.all([stats.mock.results[0].value, traces.mock.results[0].value]);
    });
    expect(screen.getByText('300')).toBeInTheDocument();
    expect(screen.queryByText('70')).not.toBeInTheDocument();
  });
});
