// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { useAuth } from '../../contexts/AuthContext';
import { BackendApiDetail } from '../../pages/BackendApis/BackendApiDetail';
import { backendApisService } from '../../services/backendApisApi';
import { createAuthMock, mockBackendApi, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('../../services/backendApisApi', () => ({
  backendApisService: { getBackendApi: vi.fn() },
}));

function ApiListLocation() {
  const { pathname, search } = useLocation();
  return <output>{pathname + search}</output>;
}

function renderDetail() {
  const user = userEvent.setup();
  renderWithProviders(
    <ToastProvider>
      <Routes>
        <Route path="/backend-apis/:id" element={<BackendApiDetail />} />
        <Route path="/apis" element={<ApiListLocation />} />
      </Routes>
    </ToastProvider>,
    { route: '/backend-apis/bapi-1' }
  );
  return user;
}

describe('regression/CAB-3013', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('tenant-admin'));
    vi.mocked(backendApisService.getBackendApi).mockResolvedValue(mockBackendApi());
  });

  it('returns to the backends tab with the named back button', async () => {
    const user = renderDetail();
    const back = await screen.findByRole('button', { name: 'Back to backend APIs' });
    expect(back).toHaveAttribute('type', 'button');
    expect(back.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.click(back);
    expect(await screen.findByText('/apis?tab=backends')).toBeInTheDocument();
  });

  it('dismisses the edit form with the named close button', async () => {
    const user = renderDetail();
    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    const heading = screen.getByRole('heading', { name: 'Edit Configuration' });
    const close = screen.getByRole('button', { name: 'Close edit panel' });
    expect(close).toHaveAttribute('type', 'button');
    expect(close.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.click(close);
    expect(heading).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument();
  });
});
