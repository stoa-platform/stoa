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

  it.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    'loads assignments by catalog ID only on Deployments for %s',
    async (role) => {
      vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
      vi.spyOn(apiService, 'getApi').mockResolvedValue(mockAPI());
      vi.spyOn(apiService, 'getApiLifecycleState').mockResolvedValue({
        catalog_id: 'catalog-1',
        deployments: [],
      } as ApiLifecycleState);
      const empty = { items: [], total: 0, page: 1, page_size: 100 };
      const list = vi.spyOn(apiService, 'getApiGatewayAssignments').mockResolvedValue(empty);
      vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue(empty);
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
      expect(await screen.findByText('No gateway assignments.')).toBeVisible();
      expect(list).toHaveBeenCalledWith('acme', 'catalog-1');
      const canAssign = role === 'cpi-admin' || role === 'tenant-admin';
      expect(Boolean(screen.queryByText('Add assignment'))).toBe(canAssign);
    }
  );
});
