// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PortalEnvironment } from '../../contexts/EnvironmentContext';
import {
  useApplications,
  useCreateApplication,
  useDeleteApplication,
} from '../../hooks/useApplications';
import { applicationsService } from '../../services/applications';
import type { Application, PaginatedResponse } from '../../types';

let activeEnvironment: PortalEnvironment;
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment }),
}));

vi.mock('../../services/applications', () => ({
  applicationsService: {
    listApplications: vi.fn(),
    createApplication: vi.fn(),
    deleteApplication: vi.fn(),
  },
}));

const request = { name: 'reader', display_name: 'Reader', redirect_uris: [] };
const application: Application = {
  ...request,
  id: 'app-1',
  client_id: 'reader',
  status: 'active',
  api_subscriptions: [],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};
const created = { ...application, client_secret: null };
const empty: PaginatedResponse<Application> = {
  items: [],
  page: 1,
  pageSize: 20,
  total: 0,
  totalPages: 0,
};
const params = { environment: 'dev' };
const inactive = ['dev', 'applications', { page: 2 }];
const staging = ['staging', 'applications', undefined];
const detail = ['dev', 'application', application.id];
const unrelated = ['dev', 'subscriptions'];

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((complete) => {
    resolve = complete;
  });
  return { promise, resolve };
}

describe('regression/CAB-3045', () => {
  let client: QueryClient;

  function wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }

  beforeEach(() => {
    activeEnvironment = 'dev';
    vi.resetAllMocks();
    vi.mocked(applicationsService.listApplications).mockResolvedValue(empty);
    vi.mocked(applicationsService.createApplication).mockResolvedValue(created);
    vi.mocked(applicationsService.deleteApplication).mockResolvedValue(undefined);
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(inactive, empty);
    client.setQueryData(staging, empty);
    client.setQueryData(detail, application);
    client.setQueryData(unrelated, []);
  });

  async function renderApplications() {
    const { result } = renderHook(
      () => ({
        picker: useApplications(),
        myApps: useApplications(params),
        create: useCreateApplication(),
      }),
      { wrapper }
    );
    await waitFor(() => {
      expect(result.current.picker.data).toEqual(empty);
      expect(result.current.myApps.data).toEqual(empty);
    });
    expect(result.current.picker.isStale).toBe(false);
    expect(result.current.myApps.isStale).toBe(false);
    expect(applicationsService.listApplications).toHaveBeenCalledTimes(2);
    return result;
  }

  it('refreshes the active environment application lists after creation', async () => {
    const result = await renderApplications();
    const list = vi.mocked(applicationsService.listApplications);
    list.mockClear();
    const refetch = deferred<PaginatedResponse<Application>>();
    list.mockReturnValue(refetch.promise);

    act(() => result.current.create.mutate(request));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    expect(list).toHaveBeenCalledWith(undefined);
    expect(list).toHaveBeenCalledWith(params);
    // Neither list may contain the creation response while the reads are in flight.
    expect(client.getQueryData(['dev', 'applications', undefined])).toEqual(empty);
    expect(client.getQueryData(['dev', 'applications', params])).toEqual(empty);

    const page = { ...empty, items: [application], total: 1, totalPages: 1 };
    refetch.resolve(page);
    await waitFor(() => {
      expect(result.current.picker.data).toEqual(page);
      expect(result.current.myApps.data).toEqual(page);
      expect(result.current.create.data).toEqual(created);
    });
    expect(client.getQueryState(inactive)?.isInvalidated).toBe(true);
    expect(client.getQueryData(inactive)).toEqual(empty);
    for (const key of [staging, detail, unrelated]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(false);
    }
  });

  it('leaves the cache untouched when creation fails', async () => {
    const result = await renderApplications();
    const error = new Error('Creation failed');
    vi.mocked(applicationsService.createApplication).mockRejectedValueOnce(error);

    act(() => result.current.create.mutate(request));
    await waitFor(() => expect(result.current.create.error).toBe(error));

    expect(applicationsService.listApplications).toHaveBeenCalledTimes(2);
    expect(client.getQueryCache().findAll({ stale: true })).toHaveLength(0);
  });

  it('invalidates the starting environment even if the user switches during creation', async () => {
    activeEnvironment = 'staging';
    const creation = deferred<Application>();
    vi.mocked(applicationsService.createApplication).mockReturnValueOnce(creation.promise);
    const { result, rerender } = renderHook(() => useCreateApplication(), { wrapper });
    act(() => result.current.mutate(request));
    await waitFor(() => expect(applicationsService.createApplication).toHaveBeenCalledOnce());

    activeEnvironment = 'dev';
    rerender();
    creation.resolve(created);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(client.getQueryState(staging)?.isInvalidated).toBe(true);
    expect(client.getQueryState(inactive)?.isInvalidated).toBe(false);
  });

  describe('regression/delete-application-cache-key', () => {
    it('invalidates only the active environment application lists after deletion', async () => {
      const { result } = renderHook(() => useDeleteApplication(), { wrapper });
      await act(() => result.current.mutateAsync(application.id));

      expect(client.getQueryState(inactive)?.isInvalidated).toBe(true);
      expect(client.getQueryState(detail)).toBeUndefined();
      for (const key of [staging, unrelated]) {
        expect(client.getQueryState(key)?.isInvalidated).toBe(false);
      }
    });

    it('skips invalidation when deletion fails', async () => {
      const invalidate = vi.spyOn(client, 'invalidateQueries');
      const error = new Error('Deletion failed');
      vi.mocked(applicationsService.deleteApplication).mockRejectedValueOnce(error);
      const { result } = renderHook(() => useDeleteApplication(), { wrapper });

      act(() => result.current.mutate(application.id));
      await waitFor(() => expect(result.current.error).toBe(error));
      expect(invalidate).not.toHaveBeenCalled();
    });

    it('keeps the starting environment when the user switches during deletion', async () => {
      activeEnvironment = 'staging';
      const deletion = deferred<void>();
      vi.mocked(applicationsService.deleteApplication).mockReturnValueOnce(deletion.promise);
      const { result, rerender } = renderHook(() => useDeleteApplication(), { wrapper });
      act(() => result.current.mutate(application.id));
      await waitFor(() => expect(applicationsService.deleteApplication).toHaveBeenCalledOnce());
      expect(client.getQueryState(staging)?.isInvalidated).toBe(false);

      activeEnvironment = 'dev';
      rerender();
      deletion.resolve();
      await waitFor(() => expect(result.current.isSuccess).toBe(true));

      expect(client.getQueryState(staging)?.isInvalidated).toBe(true);
      expect(client.getQueryState(inactive)?.isInvalidated).toBe(false);
    });
  });
});
