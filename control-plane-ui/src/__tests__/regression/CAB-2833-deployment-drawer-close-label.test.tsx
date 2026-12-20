// Regression for CAB-2833: the DeploymentDetailDrawer icon-only close button
// had no accessible name, so screen readers announced it as just "button".
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DeploymentDetailDrawer } from '../../pages/ApiDeployments/DeploymentDetailDrawer';
import type { GatewayDeployment } from '../../types';

vi.mock('../../services/api', () => ({
  apiService: {
    forceSyncDeployment: vi.fn().mockResolvedValue({}),
    undeployFromGateway: vi.fn().mockResolvedValue({}),
    testDeployment: vi.fn().mockResolvedValue({ reachable: true, status_code: 200 }),
  },
}));

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn() }),
}));

vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn().mockResolvedValue(false), () => null],
}));

const deployment: GatewayDeployment = {
  id: 'dep-1',
  api_catalog_id: 'cat-1',
  gateway_instance_id: 'gw-1',
  desired_state: { api_name: 'petstore', backend_url: 'http://api.example.com' },
  desired_at: '2026-03-20T10:00:00Z',
  sync_status: 'pending',
  sync_attempts: 0,
  created_at: '2026-03-20T10:00:00Z',
  updated_at: '2026-03-20T10:00:00Z',
};

describe('CAB-2833 regression: DeploymentDetailDrawer close button', () => {
  it('has the accessible name "Close deployment details" and a hidden icon', () => {
    render(<DeploymentDetailDrawer deployment={deployment} onClose={vi.fn()} onAction={vi.fn()} />);
    const closeButton = screen.getByRole('button', { name: 'Close deployment details' });
    expect(closeButton).toHaveAttribute('type', 'button');
    expect(closeButton.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });

  it('calls onClose exactly once when activated by name', async () => {
    const onClose = vi.fn();
    render(<DeploymentDetailDrawer deployment={deployment} onClose={onClose} onAction={vi.fn()} />);
    await userEvent.click(screen.getByRole('button', { name: /close deployment details/i }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
