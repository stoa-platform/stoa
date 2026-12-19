// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useDeleteApplication } from '../../hooks/useApplications';
import { applicationsService } from '../../services/applications';

vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

vi.mock('../../services/applications', () => ({
  applicationsService: { deleteApplication: vi.fn() },
}));

describe('regression/use-delete-application-cache', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(applicationsService.deleteApplication).mockResolvedValue(undefined);
  });

  it('removes only the deleted application detail in the active environment', async () => {
    const client = new QueryClient();
    const detail = ['dev', 'application', 'app-1'];
    const otherApp = ['dev', 'application', 'app-2'];
    const staging = ['staging', 'application', 'app-1'];
    client.setQueryData(detail, { id: 'app-1' });
    client.setQueryData(otherApp, { id: 'app-2' });
    client.setQueryData(staging, { id: 'app-1' });

    const { result } = renderHook(() => useDeleteApplication(), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await act(() => result.current.mutateAsync('app-1'));

    expect(applicationsService.deleteApplication).toHaveBeenCalledWith('app-1');
    expect(client.getQueryState(detail)).toBeUndefined();
    expect(client.getQueryData(otherApp)).toEqual({ id: 'app-2' });
    expect(client.getQueryData(staging)).toEqual({ id: 'app-1' });
  });
});
