// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { TraceDetail } from '../../pages/CallFlow/TraceDetail';

const { getTransactionDetail } = vi.hoisted(() => ({ getTransactionDetail: vi.fn() }));

vi.mock('../../services/api', () => ({
  apiService: { getTransactionDetail },
}));

describe('regression/trace-auth-zero-duration', () => {
  it.each([
    [0, '0µs'],
    [2, '2.00ms'],
    [null, '--'],
  ])('renders an Auth duration of %s as %s', async (duration, expected) => {
    getTransactionDetail.mockResolvedValueOnce({
      trace_id: 'trace-1',
      method: 'GET',
      path: '/example',
      status_code: 200,
      status_text: 'OK',
      started_at: '2026-01-01T00:00:00Z',
      total_duration_ms: 10,
      spans: [
        {
          name: 'auth_validation',
          service: 'keycloak',
          start_offset_ms: 0,
          duration_ms: duration,
          status: 'success',
        },
      ],
    });

    render(
      <MemoryRouter initialEntries={['/observability/live-calls/trace/trace-1']}>
        <Routes>
          <Route path="/observability/live-calls/trace/:traceId" element={<TraceDetail />} />
        </Routes>
      </MemoryRouter>
    );

    const authCard = await screen.findByLabelText('Auth');
    expect(within(authCard).getByText(expected)).toBeInTheDocument();
  });
});
