import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { APIDetail } from '../../pages/APIDetail';
import { apiService } from '../../services/api';
import { createAuthMock, mockAPI, renderWithProviders, type PersonaRole } from '../../test/helpers';
vi.mock('@/hooks/useEnvironmentMode', () => ({ useEnvironmentMode: () => ({ canDeploy: true }) }));
vi.mock('../../pages/ApiLifecyclePanel', () => ({ ApiLifecyclePanel: () => null }));

describe('regression/CAB-2953', () => {
  afterEach(() => vi.restoreAllMocks());
  const roles: PersonaRole[] = ['cpi-admin', 'tenant-admin', 'devops', 'viewer'];
  const api = mockAPI({ tenant_id: 'acme', name: 'payments' });
  it.each(roles)('retries by catalog ID for %s', async (role) => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
    vi.spyOn(apiService, 'getApi').mockResolvedValue(api);
    const lifecycle = vi.spyOn(apiService, 'getApiLifecycleState');
    vi.mocked(lifecycle, { partial: true })
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValue({ catalog_id: 'catalog-1', deployments: [] });
    const empty = { items: [], total: 0 };
    const page = { ...empty, page: 1, page_size: 100 };
    const gateways = vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue(page);
    const list = vi.spyOn(apiService, 'getApiGatewayAssignments').mockResolvedValue(empty);
    renderWithProviders(
      <ToastProvider>
        <Routes>
          <Route path="/apis/:tenantId/:apiId" element={<APIDetail />} />
        </Routes>
      </ToastProvider>,
      { route: '/apis/acme/payments' }
    );
    await userEvent.click(await screen.findByText('Deployments'));
    expect(list).not.toHaveBeenCalled();
    await userEvent.click(await screen.findByText('Retry'));
    expect(await screen.findByText('No gateway assignments.')).toBeVisible();
    expect(list).toHaveBeenCalledWith('acme', 'catalog-1');
    const canAssign = role === 'cpi-admin' || role === 'tenant-admin';
    expect(Boolean(screen.queryByText('Add assignment'))).toBe(canAssign);
    if (role === 'tenant-admin') expect(await screen.findByText(/Check gateways/)).toBeVisible();
    if (role === 'cpi-admin') expect(await screen.findByText('No gateways')).toBeVisible();
    expect(gateways).toHaveBeenCalledTimes(role === 'tenant-admin' ? 2 : Number(canAssign));
  });
});
