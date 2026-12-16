import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { Promotions } from '../../pages/Promotions';
import { apiService } from '../../services/api';
import {
  createAuthMock,
  mockAPI,
  mockGatewayDeployment,
  mockGatewayInstance,
  mockTenant,
  renderWithProviders,
} from '../../test/helpers';
import type { Promotion } from '../../types';

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn().mockResolvedValue(true), null],
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getTenants: vi.fn(),
    getApis: vi.fn(),
    getGatewayInstances: vi.fn(),
    getGatewayDeployments: vi.fn(),
    listPromotions: vi.fn(),
    getPromotionDiff: vi.fn(),
  },
}));

const promotion: Promotion = {
  id: 'promo-1',
  tenant_id: 'tenant-1',
  api_id: 'api-1',
  source_environment: 'dev',
  target_environment: 'staging',
  source_deployment_id: 'deploy-1',
  target_deployment_id: null,
  target_gateway_ids: ['gw-staging'],
  status: 'pending',
  spec_diff: null,
  message: 'Ready for staging validation',
  requested_by: 'parzival',
  approved_by: null,
  completed_at: null,
  created_at: '2026-03-08T10:00:00Z',
  updated_at: '2026-03-08T10:00:00Z',
};

describe('regression/CAB-3018', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(apiService.getTenants).mockResolvedValue([mockTenant()]);
    vi.mocked(apiService.getApis).mockResolvedValue([mockAPI({ tenant_id: promotion.tenant_id })]);
    vi.mocked(apiService.getGatewayInstances).mockResolvedValue({
      items: [
        mockGatewayInstance(),
        mockGatewayInstance({ id: 'gw-staging', environment: 'staging' }),
      ],
      total: 2,
      page: 1,
      page_size: 100,
    });
    vi.mocked(apiService.getGatewayDeployments).mockResolvedValue({
      items: [mockGatewayDeployment({ gateway_environment: 'dev' })],
      total: 1,
      page: 1,
      page_size: 100,
    });
    vi.mocked(apiService.listPromotions).mockResolvedValue({
      items: [promotion],
      total: 1,
      page: 1,
      page_size: 20,
    });
    vi.mocked(apiService.getPromotionDiff).mockResolvedValue({
      source_environment: 'dev',
      target_environment: 'staging',
      source_spec: { version: '1.0' },
      target_spec: null,
      diff_summary: {},
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('expands and collapses the promotion details once per button click', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Promotions />);

    const toggle = await screen.findByRole('button', { name: 'Promotion details' });
    expect(toggle).toHaveAttribute('type', 'button');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.queryByRole('heading', { name: 'Source (dev)' })).not.toBeInTheDocument();

    await user.click(toggle);
    expect(await screen.findByRole('heading', { name: 'Source (dev)' })).toBeVisible();
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('heading', { name: 'Source (dev)' })).not.toBeInTheDocument();
    expect(apiService.getPromotionDiff).toHaveBeenCalledTimes(1);
  });
});
