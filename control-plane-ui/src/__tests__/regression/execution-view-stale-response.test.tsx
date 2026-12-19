// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { ExecutionViewDashboard } from '../../pages/ExecutionView/ExecutionViewDashboard';
import { apiService } from '../../services/api';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

function pendingList(status: 'success' | 'error', total: number) {
  const item = {
    id: status,
    api_name: `${status} API`,
    status,
    started_at: '2026-01-01T12:00:00Z',
  };
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  }).then(() => ({ data: { items: [item], total } }));
  return { promise, resolve };
}

describe('regression/Execution View status filter', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('keeps the filtered results when the initial request finishes last', async () => {
    const initial = pendingList('success', 45);
    const filtered = pendingList('error', 21);
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.spyOn(apiService, 'get').mockImplementation((url, config) => {
      if (url.endsWith('/taxonomy')) {
        return Promise.resolve({ data: { items: [], total_executions: 45, total_errors: 21 } });
      }
      return config?.params?.status === 'error' ? filtered.promise : initial.promise;
    });

    renderWithProviders(<ExecutionViewDashboard />);
    fireEvent.change(screen.getByLabelText('Filter by status'), { target: { value: 'error' } });
    await act(async () => filtered.resolve());
    expect(screen.getByText('error API')).toBeInTheDocument();

    await act(async () => initial.resolve());
    expect(screen.getByText('error API')).toBeInTheDocument();
    expect(screen.queryByText('success API')).not.toBeInTheDocument();
    expect(screen.getByText('Page 1 of 2 (21 total)')).toBeInTheDocument();
  });
});
