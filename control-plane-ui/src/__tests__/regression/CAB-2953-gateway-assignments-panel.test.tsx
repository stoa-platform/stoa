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
  const roles: PersonaRole[] = ['cpi-admin', 'tenant-admin', 'devops', 'viewer'];
  it.each(roles)('loads assignments by catalog ID after a lifecycle retry for %s', async (role) => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
    vi.spyOn(apiService, 'getApi').mockResolvedValue(mockAPI());
    vi.spyOn(apiService, 'getApiLifecycleState')
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValue({ catalog_id: 'catalog-1', deployments: [] } as ApiLifecycleState);
    const empty = { items: [], total: 0, page: 1, page_size: 100 };
    const gateways = vi.spyOn(apiService, 'getGatewayInstances');
    gateways.mockResolvedValue({ ...empty, total: 501 });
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
    // An empty page ends pagination even when the reported total is stale.
    if (canAssign) expect(await screen.findByText('No gateways')).toBeInTheDocument();
    expect(gateways).toHaveBeenCalledTimes(canAssign ? 1 : 0);
  });
});
