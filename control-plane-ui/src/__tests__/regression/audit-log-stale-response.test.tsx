// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import i18n from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { AuditLog } from '../../pages/AuditLog';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

const mockGet = vi.hoisted(() => vi.fn());
vi.mock('../../services/api', () => ({ apiService: { get: mockGet } }));

const statsWindow = {
  window_start: '2026-05-01T00:00:00Z',
  window_end: '2026-05-08T00:00:00Z',
};

const emptyListResponse = {
  entries: [],
  total: 0,
  page: 1,
  page_size: 20,
  has_more: false,
};

const emptyStatsResponse = {
  total_events: 0,
  success_count: 0,
  failed_count: 0,
  unique_actors: 0,
  by_action: {},
  by_status: {},
  ...statsWindow,
};

async function renderWithPendingSearch() {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const pending = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });

  mockGet.mockImplementation(async (url: unknown, options?: { params?: { search?: string } }) => {
    const search = options?.params?.search;
    const path = String(url);
    if (path.endsWith('/actions')) return { data: { actions: [], ...statsWindow } };
    if (path.endsWith('/stats')) {
      if (!search) return { data: emptyStatsResponse };
      return { data: { ...emptyStatsResponse, total_events: search === 'a' ? 42 : 17 } };
    }
    if (!search) return { data: emptyListResponse };
    if (search === 'a') await pending;
    const entry = {
      id: search,
      timestamp: statsWindow.window_start,
      action: 'create',
      resource_type: 'api',
      resource_id: search,
      status: 'success',
    };
    return { data: { ...emptyListResponse, entries: [entry], total: 1 } };
  });

  renderWithProviders(<AuditLog />);
  const input = await screen.findByRole('textbox', { name: /search by actor/i });
  fireEvent.change(input, { target: { value: 'a' } });
  expect(mockGet).toHaveBeenCalledWith(
    '/v1/audit/gregarious-games',
    expect.objectContaining({ params: expect.objectContaining({ search: 'a' }) })
  );
  fireEvent.change(input, { target: { value: 'ab' } });
  expect(await screen.findByText('api/ab')).toBeInTheDocument();
  expect(screen.getByText('17')).toBeInTheDocument();
  return { resolve, reject };
}

describe('regression/audit-log-stale-response', () => {
  beforeEach(async () => {
    mockGet.mockReset();
    await i18n.changeLanguage('en');
    localStorage.clear();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('ignores stale audit results after a newer search succeeds', async () => {
    const older = await renderWithPendingSearch();
    await act(async () => older.resolve());

    expect(screen.queryByText('api/a')).not.toBeInTheDocument();
    expect(screen.getByText('api/ab')).toBeInTheDocument();
    expect(screen.getByText('17')).toBeInTheDocument();
  });

  it('ignores stale audit failures after a newer search succeeds', async () => {
    const older = await renderWithPendingSearch();
    await act(async () => older.reject(new Error('Earlier search failed')));

    expect(screen.queryByText(/Refresh failed/i)).not.toBeInTheDocument();
    expect(screen.getByText('api/ab')).toBeInTheDocument();
    expect(screen.getByText('17')).toBeInTheDocument();
  });
});
