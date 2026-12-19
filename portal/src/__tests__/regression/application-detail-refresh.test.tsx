// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { AuthProvider } from 'react-oidc-context';
import { afterEach, expect, it, vi } from 'vitest';
import { PortalEnvironmentProvider, usePortalEnvironment } from '../../contexts/EnvironmentContext';
import { useRegenerateSecret } from '../../hooks/useApplications';
import { applicationsService } from '../../services/applications';

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.removeItem('stoa-portal-active-environment');
});

it('invalidates only the original application detail after an environment switch', async () => {
  const client = new QueryClient();
  const dev = ['dev', 'application', 'app-1'];
  const staging = ['staging', 'application', 'app-1'];
  const other = ['dev', 'application', 'app-2'];
  let finish!: () => void;
  const pending = new Promise<{ client_secret: string }>((resolve) => {
    finish = () => resolve({ client_secret: '' });
  });
  const request = vi.spyOn(applicationsService, 'regenerateSecret').mockReturnValue(pending);
  const useUpdate = () => ({ ...usePortalEnvironment(), update: useRegenerateSecret('app-1') });
  const { result } = renderHook(useUpdate, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <AuthProvider authority="http://localhost" client_id="portal" redirect_uri="/">
          <PortalEnvironmentProvider>{children}</PortalEnvironmentProvider>
        </AuthProvider>
      </QueryClientProvider>
    ),
  });
  act(() => result.current.switchEnvironment('dev'));
  act(() => result.current.update.mutate());
  await waitFor(() => expect(request).toHaveBeenCalledWith('app-1'));
  act(() => result.current.switchEnvironment('staging'));
  // The switch invalidates all queries, so seed fresh entries before the request completes.
  for (const key of [dev, staging, other]) client.setQueryData(key, { id: key[2] });
  finish();
  await waitFor(() => expect(result.current.update.isSuccess).toBe(true));
  expect(client.getQueryState(dev)?.isInvalidated).toBe(true);
  expect(client.getQueryState(staging)?.isInvalidated).toBe(false);
  expect(client.getQueryState(other)?.isInvalidated).toBe(false);
});
