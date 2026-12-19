// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { HegemonDashboard } from '@/pages/HegemonDashboard';
import { createAuthMock, renderWithProviders } from '@/test/helpers';

const server = setupServer(
  http.get('*/v1/traces', () => HttpResponse.json({ traces: [], total: 0 })),
  http.get('*/v1/traces/stats/ai-sessions', () =>
    HttpResponse.json({
      days: 7,
      totals: { sessions: 1, success_rate: 100, avg_duration_ms: 7170000 },
      workers: [],
      daily: [],
    })
  )
);

describe('regression/HegemonDashboard duration rounding', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => vi.restoreAllMocks());

  it('rounds an average duration of 1h 59m 30s up to 2h 0m', async () => {
    renderWithProviders(<HegemonDashboard />);

    expect(await screen.findByText('2h 0m')).toBeInTheDocument();
    expect(screen.queryByText('1h 60m')).not.toBeInTheDocument();
  });
});
