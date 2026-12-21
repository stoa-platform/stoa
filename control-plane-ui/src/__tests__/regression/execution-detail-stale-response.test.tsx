// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { ExecutionViewDashboard } from '../../pages/ExecutionView/ExecutionViewDashboard';
import { apiService } from '../../services/api';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

function pendingDetail(id: string) {
  const item = {
    id,
    api_name: `API ${id}`,
    request_id: `request-${id}`,
    status: 'success',
    started_at: '2026-01-01T12:00:00Z',
  };
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  }).then(() => ({ data: item }));
  return { item, promise, resolve };
}

describe('regression/CAB-3185', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('keeps the latest execution detail and ignores stale responses after close', async () => {
    const a = pendingDetail('A');
    const b = pendingDetail('B');
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    const get = vi.spyOn(apiService, 'get').mockImplementation((url) => {
      if (url.endsWith('/taxonomy')) {
        return Promise.resolve({ data: { items: [], total_executions: 2, total_errors: 0 } });
      }
      if (url.endsWith('/A')) return a.promise;
      if (url.endsWith('/B')) return b.promise;
      return Promise.resolve({ data: { items: [a.item, b.item], total: 2 } });
    });

    renderWithProviders(<ExecutionViewDashboard />);
    const rowA = await screen.findByRole('button', { name: 'View execution API A' });
    fireEvent.click(rowA);
    fireEvent.click(screen.getByRole('button', { name: 'View execution API B' }));

    await act(async () => b.resolve());
    expect(screen.getByRole('dialog')).toHaveTextContent('request-B');

    await act(async () => a.resolve());
    expect(screen.getByRole('dialog')).toHaveTextContent('request-B');
    expect(screen.queryByText('request-A')).not.toBeInTheDocument();

    // Close synchronously before the new request for A resumes after await.
    get.mockClear();
    await act(async () => {
      fireEvent.click(rowA);
      expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/executions\/A$/));
      fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
