// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { CelebrationProvider } from '@stoa/shared/components/Celebration';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { QueryClient } from '@tanstack/react-query';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as AuthContext from '../../contexts/AuthContext';
import { APIs } from '../../pages/APIs';
import { createAuthMock, mockAPI, mockTenant, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev', activeConfig: { mode: 'full' } }),
}));

afterEach(() => {
  vi.restoreAllMocks();
});

describe('regression/API pagination', () => {
  it('returns to the first page when the list shrinks from 21 to 20 APIs', async () => {
    vi.spyOn(AuthContext, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    const user = userEvent.setup();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { staleTime: Infinity, gcTime: 0 } },
    });
    const tenant = mockTenant();
    const apis = Array.from({ length: 21 }, (_, i) =>
      mockAPI({
        id: `api-${i + 1}`,
        tenant_id: tenant.id,
        name: `api-${i + 1}`,
        display_name: `API ${i + 1}`,
      })
    );
    const queryKey = ['apis', '__all__', 'dev'];
    queryClient.setQueryData(['tenants'], [tenant]);
    queryClient.setQueryData(queryKey, apis);

    renderWithProviders(
      <ToastProvider>
        <CelebrationProvider>
          <APIs />
        </CelebrationProvider>
      </ToastProvider>,
      { queryClient }
    );

    await user.click(await screen.findByRole('button', { name: 'Next' }));
    expect(screen.getByText('API 21')).toBeVisible();

    queryClient.setQueryData(queryKey, apis.slice(0, 20));
    expect(await screen.findByText('API 1')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
  });
});
