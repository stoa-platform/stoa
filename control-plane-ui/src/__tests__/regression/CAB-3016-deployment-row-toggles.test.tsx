import { fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import Deployments from '../../pages/Deployments';
import { apiService } from '../../services/api';
import {
  createAuthMock,
  mockDeployment,
  mockTenant,
  renderWithProviders,
} from '../../test/helpers';
import type { TraceSummary } from '../../types';

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

const loadHistoricalLogs = vi.fn();
vi.mock('../../hooks/useDeployEvents', () => ({
  useDeployEvents: () => ({ deployStates: {}, loadHistoricalLogs }),
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getTraces: vi.fn(),
    getTraceStats: vi.fn(),
    getTrace: vi.fn(),
    getTenants: vi.fn(),
    getApis: vi.fn(),
    listDeployments: vi.fn(),
  },
}));

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}));

vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn().mockResolvedValue(false), null],
}));

async function checkToggle(name: string, content: string) {
  const button = await screen.findByRole('button', { name });
  expect(button).toHaveAttribute('type', 'button');
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  expect(screen.queryByText(content)).not.toBeInTheDocument();

  fireEvent.click(button);
  expect(button).toHaveAttribute('aria-expanded', 'true');
  expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  expect(await screen.findByText(content)).toBeVisible();

  fireEvent.click(button);
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText(content)).not.toBeInTheDocument();
}

describe('regression/CAB-3016', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(apiService.getTraces).mockResolvedValue({ traces: [], total: 0 });
    vi.mocked(apiService.getTraceStats).mockResolvedValue({
      total: 0,
      success_rate: 0,
      avg_duration_ms: 0,
      by_status: {},
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('expands and collapses the pipeline trace from its button', async () => {
    const trace: TraceSummary = {
      id: 'trace-1',
      trigger_type: 'push',
      trigger_source: 'gitlab',
      status: 'success',
      created_at: '2026-02-15T10:00:00Z',
      steps_count: 0,
      steps_completed: 0,
      steps_failed: 0,
    };
    vi.mocked(apiService.getTraces).mockResolvedValue({ traces: [trace], total: 1 });
    vi.mocked(apiService.getTrace).mockResolvedValue({ ...trace, steps: [] });

    renderWithProviders(<Deployments />);
    await checkToggle('Pipeline trace details', 'Pipeline Steps');
    expect(apiService.getTrace).toHaveBeenCalledTimes(1);
  });

  it('expands and collapses the deployment history row from its button', async () => {
    loadHistoricalLogs.mockResolvedValue(undefined);
    vi.mocked(apiService.getTenants).mockResolvedValue([mockTenant({ id: 'oasis-gunters' })]);
    vi.mocked(apiService.getApis).mockResolvedValue([]);
    vi.mocked(apiService.listDeployments).mockResolvedValue({
      items: [mockDeployment()],
      total: 1,
      page: 1,
      page_size: 20,
    });

    renderWithProviders(<Deployments />);
    fireEvent.click(screen.getByRole('button', { name: 'Deployment History' }));
    await checkToggle('Deployment details', 'Deploy Logs');
    expect(loadHistoricalLogs).toHaveBeenCalledTimes(1);
  });
});
