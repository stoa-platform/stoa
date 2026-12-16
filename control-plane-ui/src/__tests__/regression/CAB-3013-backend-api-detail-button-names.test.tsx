// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@stoa/shared/components/Toast';
import * as auth from '../../contexts/AuthContext';
import { BackendApiDetail } from '../../pages/BackendApis/BackendApiDetail';
import { backendApisService } from '../../services/backendApisApi';
import { createAuthMock, mockBackendApi, renderWithProviders } from '../../test/helpers';

function ApiListLocation() {
  const { pathname, search } = useLocation();
  return <output>{pathname + search}</output>;
}

describe('regression/CAB-3013', () => {
  beforeEach(() => {
    const api = mockBackendApi();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('tenant-admin'));
    vi.spyOn(backendApisService, 'getBackendApi').mockResolvedValue(api);

    renderWithProviders(
      <ToastProvider>
        <Routes>
          <Route path="/backend-apis/:id" element={<BackendApiDetail />} />
          <Route path="/apis" element={<ApiListLocation />} />
        </Routes>
      </ToastProvider>,
      { route: `/backend-apis/${api.id}` }
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('returns to the backends tab using the named back button', async () => {
    const user = userEvent.setup();
    const back = await screen.findByRole('button', { name: 'Back to backend APIs' });
    expect(back).toHaveAttribute('type', 'button');
    expect(back.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.click(back);

    expect(await screen.findByText('/apis?tab=backends')).toBeVisible();
  });

  it('dismisses the edit form using the named close button', async () => {
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('textbox', { name: 'Display Name' })).toBeVisible();
    const close = screen.getByRole('button', { name: 'Close edit panel' });
    expect(close).toHaveAttribute('type', 'button');
    expect(close.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.click(close);

    expect(screen.queryByRole('textbox', { name: 'Display Name' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeVisible();
  });
});
