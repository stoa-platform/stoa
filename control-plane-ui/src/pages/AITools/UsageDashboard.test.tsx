import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import type { PersonaRole } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const mockUsageData = {
  tenant_id: 'tenant-1',
  user_id: 'user-1',
  today: { period: 'today', total_calls: 0, success_rate: 100, avg_latency_ms: 0 },
  this_week: { period: 'week', total_calls: 156, success_rate: 98.1, avg_latency_ms: 145 },
  this_month: { period: 'month', total_calls: 900, success_rate: 97, avg_latency_ms: 150 },
};

const mockGetMyUsage = vi.fn();

vi.mock('../../services/mcpGatewayApi', () => ({
  mcpGatewayService: {
    getMyUsage: (...args: unknown[]) => mockGetMyUsage(...args),
    setAuthToken: vi.fn(),
    clearAuthToken: vi.fn(),
  },
}));

vi.mock('../../components/tools', () => ({
  UsageChart: ({ title }: { title?: string }) => <div data-testid="usage-chart">{title}</div>,
  UsageStatsCard: ({ title }: { title?: string }) => (
    <div data-testid="usage-stats-card">{title}</div>
  ),
}));

vi.mock('@stoa/shared/components/Skeleton', () => ({
  CardSkeleton: () => <div data-testid="card-skeleton" />,
}));

import { UsageDashboard } from './UsageDashboard';

describe('UsageDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetMyUsage.mockResolvedValue(mockUsageData);
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  });

  it('renders the heading', async () => {
    renderWithProviders(<UsageDashboard />);
    expect(await screen.findByRole('heading', { name: /Usage Dashboard/ })).toBeInTheDocument();
  });

  it('renders period selector with default option', async () => {
    renderWithProviders(<UsageDashboard />);
    expect(await screen.findByText('Last 7 days')).toBeInTheDocument();
  });

  it('renders stats cards', async () => {
    renderWithProviders(<UsageDashboard />);
    await waitFor(() => {
      expect(screen.getAllByTestId('usage-stats-card').length).toBeGreaterThanOrEqual(1);
    });
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page', async () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        renderWithProviders(<UsageDashboard />);
        expect(await screen.findByRole('heading', { name: /Usage Dashboard/ })).toBeInTheDocument();
      });
    }
  );
});
