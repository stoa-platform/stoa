import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import { createAuthMock, renderWithProviders, mockDeployment } from '../test/helpers';
import { useAuth } from '../contexts/AuthContext';
import type { PersonaRole } from '../test/helpers';

// Mock AuthContext
vi.mock('../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

// Mock EnvironmentContext
vi.mock('../contexts/EnvironmentContext', () => ({
  useEnvironment: vi.fn(() => ({
    activeEnvironment: 'dev',
    activeConfig: { name: 'dev', label: 'Development', mode: 'full', color: 'green' },
    environments: [
      { name: 'dev', label: 'Development', mode: 'full', color: 'green' },
      { name: 'staging', label: 'Staging', mode: 'full', color: 'amber' },
      { name: 'prod', label: 'Production', mode: 'read-only', color: 'red' },
    ],
    switchEnvironment: vi.fn(),
  })),
}));

// Mock useDeployEvents hook (SSE)
const mockLoadHistoricalLogs = vi.fn().mockResolvedValue(undefined);
const mockDeployStates: Record<string, unknown> = {};

vi.mock('../hooks/useDeployEvents', () => ({
  useDeployEvents: () => ({
    deployStates: mockDeployStates,
    loadHistoricalLogs: mockLoadHistoricalLogs,
  }),
}));

// Mock api service
const mockGetTraces = vi.fn().mockResolvedValue({ traces: [] });
const mockGetTraceStats = vi.fn().mockResolvedValue({
  total: 42,
  success_rate: 95.2,
  avg_duration_ms: 1250,
  by_status: { success: 40, failed: 2, pending: 0, in_progress: 0, skipped: 0 },
});
const mockGetTenants = vi.fn().mockResolvedValue([
  {
    id: 'oasis-gunters',
    name: 'oasis-gunters',
    display_name: 'Oasis Gunters',
    status: 'active',
    created_at: '2024-01-01T00:00:00Z',
    updated_at: '2024-01-01T00:00:00Z',
  },
]);
const mockGetApis = vi.fn().mockResolvedValue([]);
const mockRollback = vi.fn();
const mockConfirm = vi.fn().mockResolvedValue(false);
const mockToast = { success: vi.fn(), error: vi.fn(), info: vi.fn() };
const mockListDeployments = vi.fn().mockResolvedValue({
  items: [],
  total: 0,
  page: 1,
  page_size: 20,
});

vi.mock('../services/api', () => ({
  apiService: {
    setAuthToken: vi.fn(),
    clearAuthToken: vi.fn(),
    getTraces: (...args: unknown[]) => mockGetTraces(...args),
    getTraceStats: (...args: unknown[]) => mockGetTraceStats(...args),
    getTrace: vi.fn().mockResolvedValue(null),
    getTenants: (...args: unknown[]) => mockGetTenants(...args),
    getApis: (...args: unknown[]) => mockGetApis(...args),
    listDeployments: (...args: unknown[]) => mockListDeployments(...args),
    rollbackDeployment: (...args: unknown[]) => mockRollback(...args),
    getDeploymentLogs: vi.fn().mockResolvedValue({ items: [], total: 0 }),
  },
}));

// Mock config
vi.mock('../config', () => ({
  config: {
    api: { baseUrl: 'https://api.gostoa.dev' },
    services: {
      git: {
        provider: 'gitlab',
        label: 'GitLab',
        url: 'https://gitlab.example.com',
        webhookPath: 'webhooks/gitlab',
      },
      gitlab: { url: 'https://gitlab.example.com' },
      awx: {
        url: 'https://awx.example.com',
        getJobUrl: (id: string) => `https://awx.example.com/#/jobs/${id}`,
      },
    },
  },
}));

// Mock shared components
vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => mockToast,
}));

vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [mockConfirm, null],
}));

vi.mock('@stoa/shared/components/EmptyState', () => ({
  EmptyState: ({ description }: { description: string }) => (
    <div data-testid="empty-state">{description}</div>
  ),
}));

vi.mock('@stoa/shared/components/Skeleton', () => ({
  TableSkeleton: () => <div data-testid="table-skeleton">Loading...</div>,
}));

// Mock deploy UI components
vi.mock('../components/DeployLogViewer', () => ({
  DeployLogViewer: ({ logs }: { logs: unknown[] }) => (
    <div data-testid="deploy-log-viewer">Logs: {logs.length}</div>
  ),
}));

vi.mock('../components/DeployProgress', () => ({
  DeployProgress: ({
    currentStep,
    status,
  }: {
    currentStep: string | null;
    status: string | null;
  }) => (
    <div data-testid="deploy-progress">
      Step: {currentStep || 'none'}, Status: {status || 'none'}
    </div>
  ),
}));

import Deployments from './Deployments';

function renderComponent() {
  return renderWithProviders(<Deployments />);
}

describe('Deployments', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockGetTraces.mockResolvedValue({ traces: [] });
    mockGetTraceStats.mockResolvedValue({
      total: 42,
      success_rate: 95.2,
      avg_duration_ms: 1250,
      by_status: { success: 40, failed: 2, pending: 0, in_progress: 0, skipped: 0 },
    });
    mockListDeployments.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });
    // Reset deploy states
    Object.keys(mockDeployStates).forEach((key) => delete mockDeployStates[key]);
  });

  it('renders the Deployments heading', () => {
    renderComponent();
    expect(screen.getByRole('heading', { name: 'Deployments' })).toBeInTheDocument();
  });

  it('renders the subtitle', () => {
    renderComponent();
    expect(
      screen.getByText('GitOps pipeline monitoring and deployment history')
    ).toBeInTheDocument();
  });

  it('renders the three tab buttons', () => {
    renderComponent();
    expect(screen.getByText('Pipeline Traces')).toBeInTheDocument();
    expect(screen.getByText('Deployment History')).toBeInTheDocument();
    expect(screen.getByText('Git Config')).toBeInTheDocument();
  });

  it('shows Pipeline Traces tab content by default', async () => {
    renderComponent();
    expect(await screen.findByText('No pipeline traces yet')).toBeInTheDocument();
  });

  it('shows stats when trace data loads', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText('Total Pipelines')).toBeInTheDocument();
    });
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.getByText('95.2%')).toBeInTheDocument();
  });

  it('switches to Git Config tab', async () => {
    renderComponent();
    const configTab = screen.getByText('Git Config');
    fireEvent.click(configTab);
    expect(screen.getByText('GitOps Integration')).toBeInTheDocument();
    expect(screen.getByText('Repository Structure')).toBeInTheDocument();
    expect(screen.getByText('Webhook Configuration')).toBeInTheDocument();
  });

  it('switches to Deployment History tab', async () => {
    renderComponent();
    const historyTab = screen.getByText('Deployment History');
    fireEvent.click(historyTab);
    await waitFor(() => {
      expect(mockGetTenants).toHaveBeenCalled();
    });
  });

  it('shows auto-refresh checkbox on Pipeline Traces tab', async () => {
    renderComponent();
    expect(await screen.findByText('Auto-refresh (5s)')).toBeInTheDocument();
  });

  it('shows Refresh button', async () => {
    renderComponent();
    expect(await screen.findByText('Refresh')).toBeInTheDocument();
  });

  // 4-persona coverage for page render
  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page', () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        renderComponent();
        expect(screen.getByRole('heading', { name: 'Deployments' })).toBeInTheDocument();
      });
    }
  );

  // CAB-1673: Structural snapshot guards
  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    'snapshot: %s persona',
    (role) => {
      it('matches structural snapshot', () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        const { container } = renderComponent();
        const buttons = [...container.querySelectorAll('button')].map(
          (b) => b.textContent?.trim() || ''
        );
        const headings = [...container.querySelectorAll('h1, h2, h3')].map(
          (h) => h.textContent?.trim() || ''
        );
        const links = [...container.querySelectorAll('a[href]')].map((a) => ({
          text: a.textContent?.trim() || '',
          href: a.getAttribute('href'),
        }));
        expect({ buttons, headings, links }).toMatchSnapshot();
      });
    }
  );
});

describe('DeploymentHistoryTab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockGetTraces.mockResolvedValue({ traces: [] });
    mockGetTraceStats.mockResolvedValue({
      total: 0,
      success_rate: 0,
      avg_duration_ms: 0,
      by_status: {},
    });
    mockListDeployments.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });
    Object.keys(mockDeployStates).forEach((key) => delete mockDeployStates[key]);
  });

  async function switchToHistoryTab() {
    renderComponent();
    fireEvent.click(screen.getByText('Deployment History'));
    await waitFor(() => {
      expect(mockGetTenants).toHaveBeenCalled();
    });
  }

  it('calls listDeployments with tenant id', async () => {
    await switchToHistoryTab();
    await waitFor(() => {
      expect(mockListDeployments).toHaveBeenCalledWith('oasis-gunters', {
        api_id: undefined,
        environment: 'dev',
        status: undefined,
        page: 1,
        page_size: 20,
      });
    });
  });

  it('shows empty state when no deployments', async () => {
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    });
  });

  it('renders deployment rows with API name and environment badge', async () => {
    mockListDeployments.mockResolvedValue({
      items: [
        mockDeployment({
          api_name: 'Customer API',
          environment: 'production',
          status: 'success',
        }),
      ],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Customer API')).toBeInTheDocument();
    });
    expect(screen.getByText('PRODUCTION')).toBeInTheDocument();
  });

  it('shows rollback info for rollback deployments', async () => {
    mockListDeployments.mockResolvedValue({
      items: [
        mockDeployment({
          status: 'success',
          rollback_of: 'deploy-old',
          rollback_version: '0.9.0',
        }),
      ],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText(/rollback → v0.9.0/)).toBeInTheDocument();
    });
  });

  it('shows error message for failed deployments', async () => {
    mockListDeployments.mockResolvedValue({
      items: [
        mockDeployment({
          status: 'failed',
          error_message: 'Gateway timeout during sync',
        }),
      ],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Gateway timeout during sync')).toBeInTheDocument();
    });
  });

  it('renders pagination when multiple pages', async () => {
    mockListDeployments.mockResolvedValue({
      items: Array.from({ length: 20 }, (_, i) =>
        mockDeployment({ id: `deploy-${i}`, api_name: `API ${i}` })
      ),
      total: 45,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('1 / 3')).toBeInTheDocument();
    });
    expect(screen.getByText('Previous')).toBeInTheDocument();
    expect(screen.getByText('Next')).toBeInTheDocument();
  });

  async function requestRollback(confirmed: boolean) {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment()],
      total: 1,
      page: 1,
      page_size: 20,
    });
    mockConfirm.mockResolvedValueOnce(confirmed);
    await switchToHistoryTab();
    const button = await screen.findByRole('button', { name: 'Rollback' });
    mockListDeployments.mockClear();
    fireEvent.click(button);
    await waitFor(() => expect(mockConfirm).toHaveBeenCalledTimes(1));
  }

  it('describes the server-selected target and does nothing on cancellation', async () => {
    await requestRollback(false);
    const dialog = mockConfirm.mock.calls[0][0];
    expect(dialog.title).toBe('Rollback Deployment');
    expect(dialog.message).toContain('Payment API');
    expect(dialog.message).toContain('dev');
    expect(dialog.message).toMatch(/latest successful version/i);
    expect(dialog.message).toMatch(/may be the current version/i);
    expect(dialog.confirmLabel).toBe('Request rollback');
    expect(mockListDeployments).not.toHaveBeenCalled();
    expect(mockRollback).not.toHaveBeenCalled();
  });

  it('reports a pending request and refreshes history without claiming completion', async () => {
    mockRollback.mockResolvedValueOnce(mockDeployment({ status: 'pending' }));
    await requestRollback(true);
    await waitFor(() => expect(mockToast.success).toHaveBeenCalledTimes(1));
    expect(mockToast.success).toHaveBeenCalledWith(
      'Rollback requested for Payment API in dev. Check deployment history for progress.'
    );
    expect(mockRollback).toHaveBeenCalledTimes(1);
    expect(mockRollback).toHaveBeenCalledWith('oasis-gunters', 'deploy-1');
    expect(mockListDeployments).toHaveBeenCalledTimes(1);
    expect(mockToast.error).not.toHaveBeenCalled();
  });

  it('prevents a second request while the first is being submitted', async () => {
    let finish!: () => void;
    mockRollback.mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finish = resolve;
      })
    );
    await requestRollback(true);
    const button = screen.getByRole('button', { name: 'Rollback' });
    await waitFor(() => expect(button).toBeDisabled());
    fireEvent.click(button);
    expect(mockConfirm).toHaveBeenCalledTimes(1);
    expect(mockToast.success).not.toHaveBeenCalled();
    finish();
    await waitFor(() => expect(mockToast.success).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole('button', { name: 'Rollback' })).toBeEnabled();
  });

  it('reports a rejected request without refreshing history or showing success', async () => {
    mockRollback.mockRejectedValueOnce(new Error('Rollback unavailable'));
    await requestRollback(true);
    await waitFor(() => expect(mockToast.error).toHaveBeenCalledWith('Rollback unavailable'));
    expect(mockToast.success).not.toHaveBeenCalled();
    expect(mockListDeployments).not.toHaveBeenCalled();
  });

  // 4-persona RBAC: rollback button visibility
  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona — rollback button',
    (role) => {
      it(`${['cpi-admin', 'tenant-admin', 'devops'].includes(role) ? 'shows' : 'hides'} rollback button`, async () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        mockListDeployments.mockResolvedValue({
          items: [mockDeployment({ status: 'success' })],
          total: 1,
          page: 1,
          page_size: 20,
        });
        await switchToHistoryTab();
        await waitFor(() => {
          expect(screen.getByText('Payment API')).toBeInTheDocument();
        });
        if (['cpi-admin', 'tenant-admin', 'devops'].includes(role)) {
          expect(screen.getByText('Rollback')).toBeInTheDocument();
        } else {
          expect(screen.queryByText('Rollback')).not.toBeInTheDocument();
        }
      });
    }
  );

  it('does not show rollback for non-success deployments', async () => {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ status: 'failed' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });
    expect(screen.queryByText('Rollback')).not.toBeInTheDocument();
  });

  it('renders filter dropdowns', async () => {
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Tenant')).toBeInTheDocument();
    });
    expect(screen.getByText('API')).toBeInTheDocument();
    expect(screen.getByText('Environment')).toBeInTheDocument();
    expect(screen.getByText('Status')).toBeInTheDocument();
  });
});

describe('DeploymentHistoryTab — expandable rows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockGetTraces.mockResolvedValue({ traces: [] });
    mockGetTraceStats.mockResolvedValue({
      total: 0,
      success_rate: 0,
      avg_duration_ms: 0,
      by_status: {},
    });
    Object.keys(mockDeployStates).forEach((key) => delete mockDeployStates[key]);
  });

  async function switchToHistoryTab() {
    renderComponent();
    fireEvent.click(screen.getByText('Deployment History'));
    await waitFor(() => {
      expect(mockGetTenants).toHaveBeenCalled();
    });
  }

  it('expands a row and shows deploy log viewer', async () => {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: 'deploy-1', status: 'success' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    // Click to expand
    fireEvent.click(screen.getByText('Payment API'));

    await waitFor(() => {
      expect(screen.getByTestId('deploy-log-viewer')).toBeInTheDocument();
    });
    expect(screen.getByText('Deploy Logs')).toBeInTheDocument();
  });

  it('loads historical logs when expanding a completed deployment', async () => {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: 'deploy-1', status: 'success' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Payment API'));

    await waitFor(() => {
      expect(mockLoadHistoricalLogs).toHaveBeenCalledWith('deploy-1');
    });
  });

  it('shows deploy progress for in-progress deployment', async () => {
    const deployId = 'deploy-live';
    Object.assign(mockDeployStates, {
      [deployId]: { logs: [], currentStep: 'sync', status: 'in_progress' },
    });
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: deployId, status: 'in_progress' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    // Click to expand
    fireEvent.click(screen.getByText('Payment API'));

    await waitFor(() => {
      expect(screen.getByTestId('deploy-progress')).toBeInTheDocument();
    });
    expect(screen.getByText(/Step: sync/)).toBeInTheDocument();
  });

  it('shows live indicator for in-progress deployments', async () => {
    const deployId = 'deploy-live';
    Object.assign(mockDeployStates, {
      [deployId]: { logs: [], currentStep: 'init', status: 'in_progress' },
    });
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: deployId, status: 'in_progress' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    // Expand to see live indicator
    fireEvent.click(screen.getByText('Payment API'));
    await waitFor(() => {
      expect(screen.getByText('Live')).toBeInTheDocument();
    });
  });

  it('collapses expanded row on second click', async () => {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: 'deploy-1', status: 'success' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    // Expand
    fireEvent.click(screen.getByText('Payment API'));
    await waitFor(() => {
      expect(screen.getByTestId('deploy-log-viewer')).toBeInTheDocument();
    });

    // Collapse
    fireEvent.click(screen.getByText('Payment API'));
    await waitFor(() => {
      expect(screen.queryByTestId('deploy-log-viewer')).not.toBeInTheDocument();
    });
  });

  it('shows expanded detail with spec hash', async () => {
    mockListDeployments.mockResolvedValue({
      items: [mockDeployment({ id: 'deploy-1', status: 'success', spec_hash: 'abc123def456789' })],
      total: 1,
      page: 1,
      page_size: 20,
    });
    await switchToHistoryTab();
    await waitFor(() => {
      expect(screen.getByText('Payment API')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Payment API'));
    await waitFor(() => {
      expect(screen.getByText('abc123def456')).toBeInTheDocument();
    });
  });
});
