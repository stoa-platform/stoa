// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { HegemonDashboard } from '@/pages/HegemonDashboard';
import { createAuthMock, renderWithProviders } from '@/test/helpers';

const server = setupServer(
  http.get('*/v1/traces', () => HttpResponse.json({ traces: [], total: 0 }))
);

describe('regression/HegemonDashboard worker activity', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => {
    server.resetHandlers();
    vi.restoreAllMocks();
  });

  it('updates the same worker from Idle to Active after refresh', async () => {
    const user = userEvent.setup();
    let lastActivity = new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString();
    server.use(
      http.get('*/v1/traces/stats/ai-sessions', () =>
        HttpResponse.json({
          days: 7,
          totals: { sessions: 1, success_rate: 100 },
          workers: [
            { worker: 'worker-1', sessions: 1, success_rate: 100, last_activity: lastActivity },
          ],
          daily: [],
        })
      )
    );
    renderWithProviders(<HegemonDashboard />);
    expect(await screen.findByText('Idle')).toBeInTheDocument();

    lastActivity = new Date().toISOString();
    await user.click(screen.getByRole('button', { name: 'Refresh' }));

    expect(await screen.findByText('Active')).toBeInTheDocument();
    expect(screen.queryByText('Idle')).not.toBeInTheDocument();
  });
});
