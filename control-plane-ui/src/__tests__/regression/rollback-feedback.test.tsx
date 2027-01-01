import { ToastProvider } from '@stoa/shared/components/Toast';
import { fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import Deployments from '../../pages/Deployments';
import { apiService } from '../../services/api';
import {
  createAuthMock,
  mockDeployment,
  mockTenant,
  renderWithProviders,
} from '../../test/helpers';

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

vi.mock('../../hooks/useDeployEvents', () => ({
  useDeployEvents: () => ({ deployStates: {}, loadHistoricalLogs: vi.fn() }),
}));

describe('regression/rollback-feedback', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('confirms the target policy and shows an accepted request for a pending rollback', async () => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('devops'));
    vi.spyOn(apiService, 'getTraces').mockResolvedValue({ traces: [], total: 0 });
    vi.spyOn(apiService, 'getTraceStats').mockResolvedValue({
      total: 0,
      success_rate: 0,
      avg_duration_ms: 0,
      by_status: {},
    });
    vi.spyOn(apiService, 'getTenants').mockResolvedValue([mockTenant({ id: 'oasis-gunters' })]);
    vi.spyOn(apiService, 'getApis').mockResolvedValue([]);
    vi.spyOn(apiService, 'listDeployments').mockResolvedValue({
      items: [mockDeployment()],
      total: 1,
      page: 1,
      page_size: 20,
    });
    const rollback = vi
      .spyOn(apiService, 'rollbackDeployment')
      .mockResolvedValue(
        mockDeployment({ id: 'rollback-1', status: 'pending', rollback_of: 'deploy-1' })
      );

    renderWithProviders(
      <ToastProvider>
        <Deployments />
      </ToastProvider>
    );
    fireEvent.click(screen.getByRole('button', { name: 'Deployment History' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Rollback' }));
    expect(await screen.findByText(/latest successful version/i)).toBeVisible();
    expect(rollback).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Request rollback' }));
    expect(await screen.findByText(/Rollback requested for Payment API in dev/)).toBeVisible();
    expect(screen.queryByText(/rolled back successfully/i)).not.toBeInTheDocument();
    expect(rollback).toHaveBeenCalledTimes(1);
    expect(rollback).toHaveBeenCalledWith('oasis-gunters', 'deploy-1');
  });
});
