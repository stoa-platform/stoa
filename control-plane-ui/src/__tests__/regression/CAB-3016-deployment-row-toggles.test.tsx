// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import Deployments from '../../pages/Deployments';
import { apiService } from '../../services/api';
import {
  createAuthMock,
  mockDeployment,
  mockTenant,
  renderWithProviders,
} from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

const loadHistoricalLogs = vi.fn().mockResolvedValue(undefined);
vi.mock('../../hooks/useDeployEvents', () => ({
  useDeployEvents: () => ({ deployStates: {}, loadHistoricalLogs }),
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getTraces: vi.fn().mockResolvedValue({
      traces: [
        {
          id: 'trace-1',
          trigger_type: 'push',
          status: 'success',
          created_at: '2026-02-15T10:00:00Z',
          steps_count: 0,
          steps_completed: 0,
          steps_failed: 0,
        },
      ],
    }),
    getTraceStats: vi.fn().mockResolvedValue({ total: 1, success_rate: 100, avg_duration_ms: 10 }),
    getTrace: vi.fn().mockResolvedValue({ id: 'trace-1', steps: [] }),
    getTenants: async () => [mockTenant({ id: 'oasis-gunters' })],
    getApis: async () => [],
    listDeployments: async () => ({ items: [mockDeployment()], total: 1, page: 1, page_size: 20 }),
  },
}));

vi.mock('../../config', () => ({
  config: { services: { git: { label: 'GitLab' } } },
}));

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn() }),
}));

vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn().mockResolvedValue(false), null],
}));

vi.mock('../../components/DeployLogViewer', () => ({
  DeployLogViewer: () => <div data-testid="deploy-log-viewer" />,
}));

vi.mock('../../components/DeployProgress', () => ({
  DeployProgress: () => <div data-testid="deploy-progress" />,
}));

async function checkToggle(name: string, content: string) {
  const button = await screen.findByRole('button', { name });
  expect(button).toHaveAttribute('type', 'button');
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  expect(screen.queryByText(content)).not.toBeInTheDocument();

  fireEvent.click(button);
  expect(screen.getByRole('button', { name })).toHaveAttribute('aria-expanded', 'true');
  expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  expect(await screen.findByText(content)).toBeVisible();

  fireEvent.click(button);
  expect(screen.getByRole('button', { name })).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText(content)).not.toBeInTheDocument();
}

describe('Deployment row toggles', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  });

  it('expands and collapses pipeline trace details with one click each', async () => {
    renderWithProviders(<Deployments />);
    await checkToggle('Pipeline trace details', 'Pipeline Steps');
    expect(apiService.getTrace).toHaveBeenCalledTimes(1);
  });

  it('expands and collapses deployment history details with one click each', async () => {
    renderWithProviders(<Deployments />);
    fireEvent.click(screen.getByRole('button', { name: 'Deployment History' }));
    await checkToggle('Deployment details', 'Deploy Logs');
    expect(loadHistoricalLogs).toHaveBeenCalledTimes(1);
  });
});
