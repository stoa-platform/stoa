import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { APIDetail } from '../../pages/APIDetail';
import { apiService, type ApiLifecycleState } from '../../services/api';
import { createAuthMock, mockAPI, renderWithProviders, type PersonaRole } from '../../test/helpers';

vi.mock('../../hooks/useEnvironmentMode', () => ({
  useEnvironmentMode: () => ({ canDeploy: true }),
}));
vi.mock('../../pages/ApiLifecyclePanel', () => ({ ApiLifecyclePanel: () => null }));

describe('regression/CAB-2953', () => {
  afterEach(() => vi.restoreAllMocks());

  async function openDeployments(role: PersonaRole) {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
    vi.spyOn(apiService, 'getApi').mockResolvedValue(mockAPI());
    const empty = { items: [], total: 0, page: 1, page_size: 100 };
    vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue(empty);
    const list = vi.spyOn(apiService, 'getApiGatewayAssignments').mockResolvedValue(empty);
    renderWithProviders(
      <ToastProvider>
        <Routes>
          <Route path="/apis/:tenantId/:apiId" element={<APIDetail />} />
        </Routes>
      </ToastProvider>,
      { route: '/apis/acme/payments' }
    );
    const tab = await screen.findByText('Deployments');
    expect(list).not.toHaveBeenCalled();
    await userEvent.click(tab);
    return list;
  }

  const roles: PersonaRole[] = ['cpi-admin', 'tenant-admin', 'devops', 'viewer'];
  it.each(roles)('loads assignments by catalog ID on Deployments for %s', async (role) => {
    const state = { catalog_id: 'catalog-1', deployments: [] } as ApiLifecycleState;
    vi.spyOn(apiService, 'getApiLifecycleState').mockResolvedValue(state);
    const list = await openDeployments(role);
    expect(await screen.findByText('No gateway assignments.')).toBeVisible();
    expect(list).toHaveBeenCalledWith('acme', 'catalog-1');
    const canAssign = role === 'cpi-admin' || role === 'tenant-admin';
    expect(Boolean(screen.queryByText('Add assignment'))).toBe(canAssign);
  });

  it('explains why assignments are unavailable when lifecycle lookup fails', async () => {
    vi.spyOn(apiService, 'getApiLifecycleState').mockRejectedValue(new Error('Unavailable'));
    const list = await openDeployments('cpi-admin');
    expect(await screen.findByText(/Could not load gateway assignments/)).toBeVisible();
    expect(list).not.toHaveBeenCalled();
  });
});
