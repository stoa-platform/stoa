import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RequestExplorerDashboard } from './RequestExplorerDashboard';
import { createAuthMock } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import { usePrometheusQuery } from '../../hooks/usePrometheus';
import type { PersonaRole } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

vi.mock('../../components/SubNav', () => ({
  SubNav: () => null,
}));

// Mock dependencies
vi.mock('../../hooks/usePrometheus', () => ({
  usePrometheusQuery: vi.fn(),
  scalarValue: vi.fn(() => null),
  groupByLabel: vi.fn(() => ({})),
}));

describe('RequestExplorerDashboard', () => {
  const refetchByQuery = new Map<string, Mock<() => Promise<void>>>();

  beforeEach(() => {
    vi.clearAllMocks();
    refetchByQuery.clear();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(usePrometheusQuery).mockImplementation((query) => {
      let refetch = refetchByQuery.get(query);
      if (!refetch) {
        refetch = vi.fn<() => Promise<void>>().mockResolvedValue(undefined);
        refetchByQuery.set(query, refetch);
      }
      return { data: null, loading: false, error: null, refetch };
    });
  });

  it('renders the page title', () => {
    render(<RequestExplorerDashboard />);
    expect(screen.getByText('Request Explorer')).toBeInTheDocument();
  });

  it('renders the page subtitle', () => {
    render(<RequestExplorerDashboard />);
    expect(
      screen.getByText('Analyze API traffic patterns and error distribution')
    ).toBeInTheDocument();
  });

  it('shows and queries Total Requests for the default 1h range', () => {
    render(<RequestExplorerDashboard />);

    expect(screen.getByRole('button', { name: '1h' })).toBeVisible();
    expect(screen.getByText('Total Requests (1h)')).toBeVisible();
    expect(vi.mocked(usePrometheusQuery).mock.calls.map(([query]) => query)).toContain(
      'sum(increase(stoa_http_requests_total[1h]))'
    );
  });

  it('updates the Total Requests label and query when 24h is selected', async () => {
    const user = userEvent.setup();
    render(<RequestExplorerDashboard />);

    vi.mocked(usePrometheusQuery).mockClear();
    await user.click(screen.getByRole('button', { name: '24h' }));

    expect(screen.getByText('Total Requests (24h)')).toBeVisible();
    expect(screen.queryByText('Total Requests (1h)')).not.toBeInTheDocument();
    expect(vi.mocked(usePrometheusQuery).mock.calls.map(([query]) => query)).toContain(
      'sum(increase(stoa_http_requests_total[24h]))'
    );
  });

  it('renders refresh button', () => {
    render(<RequestExplorerDashboard />);
    const refreshButton = screen.getByText('Refresh');
    expect(refreshButton).toBeInTheDocument();
  });

  it('shows KPI stat cards', () => {
    render(<RequestExplorerDashboard />);
    expect(screen.getByText(/Total Requests/i)).toBeInTheDocument();
    expect(screen.getByText(/Success Rate/i)).toBeInTheDocument();
    expect(screen.getByText(/Avg Response Time/i)).toBeInTheDocument();
    expect(screen.getByText(/Active Endpoints/i)).toBeInTheDocument();
  });

  it('shows "--" for null values', () => {
    render(<RequestExplorerDashboard />);
    const dashes = screen.getAllByText('--');
    expect(dashes.length).toBeGreaterThan(0);
  });

  it('renders top endpoints section', () => {
    render(<RequestExplorerDashboard />);
    expect(screen.getByText('Top Endpoints')).toBeInTheDocument();
  });

  it('renders link to error snapshots', () => {
    render(<RequestExplorerDashboard />);
    const errorLink = screen.getByText('Error Snapshots');
    expect(errorLink.closest('a')).toHaveAttribute('href', '/errors');
  });

  it('refetches every active query when Refresh is clicked', async () => {
    const user = userEvent.setup();
    render(<RequestExplorerDashboard />);

    expect(refetchByQuery.size).toBeGreaterThan(0);
    for (const [query, refetch] of refetchByQuery) {
      expect(refetch, query).not.toHaveBeenCalled();
    }

    await user.click(screen.getByRole('button', { name: 'Refresh' }));

    for (const [query, refetch] of refetchByQuery) {
      expect(refetch, query).toHaveBeenCalledTimes(1);
    }
  });

  it('displays last refresh time', () => {
    render(<RequestExplorerDashboard />);
    const timeElements = screen.getAllByText(/:/);
    expect(timeElements.length).toBeGreaterThan(0);
  });

  it('shows "No request data" message when no endpoint data', () => {
    render(<RequestExplorerDashboard />);
    expect(
      screen.getByText(/No request data in this time range|Metrics unavailable/)
    ).toBeInTheDocument();
  });

  it('shows all three time range options', () => {
    render(<RequestExplorerDashboard />);
    expect(screen.getByText('1h')).toBeInTheDocument();
    expect(screen.getByText('6h')).toBeInTheDocument();
    expect(screen.getByText('24h')).toBeInTheDocument();
  });

  it('displays subtitles for KPI cards', () => {
    render(<RequestExplorerDashboard />);
    expect(screen.getByText('2xx responses')).toBeInTheDocument();
    expect(screen.getByText('Mean latency')).toBeInTheDocument();
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page', () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        render(<RequestExplorerDashboard />);
        expect(screen.getByText('Request Explorer')).toBeInTheDocument();
      });
    }
  );
});
